"""預先聚合：一個指令產生網站需要的所有小檔（app/data/，進 git）。

為什麼要預先算：網站每次互動若都去掃 9.6 億列的 OD 明細會很慢，而且部署時沒有 data/processed。
先把「網站需要的粒度」算好存成小檔，網頁只讀小檔。

用法：
    .venv\\Scripts\\python.exe src/precompute.py                # 全部（基礎聚合 → 分群 → 異常 → 疫情 → 天氣，約 5 分鐘）
    .venv\\Scripts\\python.exe src/precompute.py --base-only    # 只做基礎聚合（不重跑分析腳本）

基礎聚合輸出：
    station_hour_daily.parquet  date, hour, station, entries, exits        每站 × 每小時 × 每天
    station_hour_avg.parquet    year, day_type, hour, station, entries, exits, n_days
                                每站 × 每小時 × 工作日／放假日 的「平均每日人次」，依年份分開
                                分母是「該站該年實際有營運（有資料）的天數」，進站、出站分開算；n_days 是進站的天數
    system_daily.parquet        date, entries, n_hours                     全系統每天總人次（日期選單用）
    station_top_dest.parquet    year, day_type, station, rank, dest, trips_per_day, share   每站最常去的 10 站
    stations.csv                station_name, lines, lat, lon
    lines.json                  各路線的名稱、代表色、車站座標序列（畫路線用）
    summary.json                首頁的關鍵數字
分析腳本輸出（依序執行，後面的會用到前面的結果）：
    analysis/03_clustering.py   station_clusters.csv、cluster_profiles.csv
    analysis/05_anomaly.py      anomaly_events.csv、anomaly_curves.parquet（需先有 data/processed/plaza_events.csv）
    analysis/06_covid.py        covid_recovery.csv、covid_monthly.csv
    analysis/07_weather.py      weather_*.csv（需先有 data/processed/weather*.parquet）

名詞：工作日 = is_holiday 為 False（含週六補班），放假日 = True，與 src/analysis.py 相同。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).absolute().parent))
from analysis import _where  # noqa: E402  日期條件（含分區裁剪）沿用同一套寫法
from db import query  # noqa: E402
from stations import LINES, STATIONS_PATH  # noqa: E402

ROOT = Path(__file__).absolute().parent.parent
APP_DATA = ROOT / "app" / "data"
MAX_TOTAL_MB = 100          # app/data 總大小上限（GitHub 與免費部署的考量）
TOP_N = 10
SCRIPTS = [["analysis/03_clustering.py"], ["analysis/05_anomaly.py", "--no-lgbm"], ["analysis/06_covid.py"], ["analysis/07_weather.py"]]


def _size(p: Path) -> str:
    return f"{p.stat().st_size / 1024 / 1024:.2f} MB"


def station_hourly(start=None, end=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """每站 × 每小時的進站、出站人次：回傳（每天明細, 依年份的工作日／放假日平均），並存檔。"""
    where, params = _where(start, end)
    # 進站與出站分開 GROUP BY，再 FULL JOIN：某站某時段可能只有進或只有出（例如環狀線沒有出站資料）
    daily = query(f"""
        WITH e AS (SELECT date, hour, origin AS station, SUM(count) AS entries FROM od {where} GROUP BY ALL),
             x AS (SELECT date, hour, destination AS station, SUM(count) AS exits FROM od {where} GROUP BY ALL)
        SELECT date, hour, station, COALESCE(entries, 0) AS entries, COALESCE(exits, 0) AS exits
        FROM e FULL JOIN x USING (date, hour, station)
        ORDER BY date, hour, station
    """, params * 2)

    known = set(pd.read_csv(STATIONS_PATH)["station_name"])
    unknown = set(daily["station"]) - known
    if unknown:
        raise ValueError(f"有站名不在 stations.csv：{unknown}")

    daily["date"] = pd.to_datetime(daily["date"]).dt.date
    daily["hour"] = daily["hour"].astype("int8")
    daily["station"] = daily["station"].astype("category")
    daily[["entries", "exits"]] = daily[["entries", "exits"]].astype("int32")

    # 平均：分母是「該站實際有營運的天數」，不是全年天數。
    # 否則年中才通車（廣慈/奉天宮 2026-08-30）、停駛（2024 花蓮地震後環狀線中原、板新、橋和）、
    # 或出站資料中斷（環狀線 2023-05-23 起）的站，平均會被沒資料的日子拉低。
    days = query(f"SELECT DISTINCT date, is_holiday FROM od {where}", params)
    days["date"] = pd.to_datetime(days["date"]).dt.date
    days["year"] = pd.to_datetime(days["date"]).dt.year.astype("int16")
    days["day_type"] = days["is_holiday"].map({False: "工作日", True: "放假日"})

    key = ["year", "day_type", "station"]
    per_day = daily.groupby(["date", "station"], observed=True)[["entries", "exits"]].sum().reset_index().merge(days, on="date")
    open_days = (per_day.assign(n_in=per_day["entries"] > 0, n_out=per_day["exits"] > 0)
                 .groupby(key, observed=True)[["n_in", "n_out"]].sum().reset_index())

    d = daily.merge(days[["date", "year", "day_type"]], on="date")
    avg = (d.groupby(["year", "day_type", "hour", "station"], observed=True)[["entries", "exits"]]
           .sum().reset_index().merge(open_days, on=key))
    avg = avg[avg["n_in"] > 0]          # 還沒通車的站不列
    avg["entries"] = (avg["entries"] / avg["n_in"]).astype("float32")
    avg["exits"] = (avg["exits"] / avg["n_out"].replace(0, float("nan"))).fillna(0).astype("float32")
    avg["n_days"] = avg["n_in"].astype("int16")
    avg = avg.drop(columns=["n_in", "n_out"]).reset_index(drop=True)

    APP_DATA.mkdir(parents=True, exist_ok=True)
    # 依日期排序＋小的 row group：網頁查「某一天」時只需要讀到那幾塊，不必載入 860 萬列
    daily.to_parquet(APP_DATA / "station_hour_daily.parquet", index=False, row_group_size=100_000)
    avg.to_parquet(APP_DATA / "station_hour_avg.parquet", index=False)
    sysd = daily.groupby("date").agg(entries=("entries", "sum"), n_hours=("hour", "nunique")).reset_index()
    sysd.to_parquet(APP_DATA / "system_daily.parquet", index=False)
    return daily, avg


def top_destinations(avg: pd.DataFrame, start=None, end=None) -> pd.DataFrame:
    """每站（分年份、工作日／放假日）最常去的 10 個目的地；不含同站進出。"""
    where, params = _where(start, end, "origin <> destination")
    df = query(f"""
        WITH s AS (
            SELECT date_part('year', date)::SMALLINT AS year, od.is_holiday AS h, origin AS station, destination AS dest, SUM(count) AS n
            FROM od {where} GROUP BY ALL
        ), r AS (
            SELECT *, n / SUM(n) OVER (PARTITION BY year, h, station) AS share,
                   ROW_NUMBER() OVER (PARTITION BY year, h, station ORDER BY n DESC, dest) AS rank
            FROM s WHERE n > 0
        )
        SELECT year, CASE WHEN h THEN '放假日' ELSE '工作日' END AS day_type, station, rank, dest, n, share
        FROM r WHERE rank <= {TOP_N} ORDER BY ALL
    """, params)
    n_days = avg.groupby(["year", "day_type", "station"], observed=True)["n_days"].first().reset_index()
    n_days["station"] = n_days["station"].astype(str)
    df = df.merge(n_days, on=["year", "day_type", "station"])
    df["trips_per_day"] = (df["n"] / df["n_days"]).astype("float32")
    df["share"] = df["share"].astype("float32")
    df["rank"] = df["rank"].astype("int8")
    out = df[["year", "day_type", "station", "rank", "dest", "trips_per_day", "share"]]
    out.to_parquet(APP_DATA / "station_top_dest.parquet", index=False)
    return out


def export_summary(daily: pd.DataFrame, total: int, od_rows: int) -> dict:
    """首頁關鍵數字。最繁忙車站以「進站＋出站」計。"""
    n_days = daily["date"].nunique()
    by_st = daily.groupby("station", observed=True)[["entries", "exits"]].sum().sum(axis=1)
    s = {"od_rows": od_rows, "total_trips": total, "n_days": int(n_days), "n_stations": int(daily["station"].nunique()),
         "date_min": str(daily["date"].min()), "date_max": str(daily["date"].max()),
         "avg_daily_trips": total / n_days, "busiest_station": str(by_st.idxmax()),
         "busiest_per_day": float(by_st.max() / n_days)}
    (APP_DATA / "summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    return s


def run_scripts() -> None:
    """依序執行會輸出到 app/data 的分析腳本；任何一個失敗就停下來。"""
    env = {**os.environ, "PYTHONUTF8": "1", "MPLBACKEND": "Agg"}
    for cmd in SCRIPTS:
        t0 = time.time()
        print(f"執行 {' '.join(cmd)} …", flush=True)
        r = subprocess.run([sys.executable, str(ROOT / cmd[0]), *cmd[1:]], cwd=ROOT, env=env,
                           capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            raise SystemExit(f"{cmd[0]} 失敗：\n{r.stderr[-2000:]}")
        print(f"  完成（{time.time() - t0:.0f} 秒）", flush=True)


def check_size() -> None:
    files = sorted((f for f in APP_DATA.iterdir() if f.is_file() and f.name != ".gitkeep"), key=lambda f: -f.stat().st_size)
    total = sum(f.stat().st_size for f in files) / 1024 / 1024
    print("app/data：" + "、".join(f"{f.name} {_size(f)}" for f in files))
    print(f"合計 {total:.1f} MB（上限 {MAX_TOTAL_MB} MB）{'✔' if total <= MAX_TOTAL_MB else '✘'}")
    if total > MAX_TOTAL_MB:
        raise SystemExit("app/data 超過大小上限")


def export_stations() -> None:
    """複製車站座標，並把 LINES 轉成每段路線的座標序列（給地圖畫路線）。"""
    st = pd.read_csv(STATIONS_PATH)[["station_name", "lines", "lat", "lon"]]
    st.to_csv(APP_DATA / "stations.csv", index=False, encoding="utf-8")
    pos = st.set_index("station_name")[["lon", "lat"]].to_dict("index")
    out = []
    for code, (name, color, segments) in LINES.items():
        for seg in segments:
            out.append({"code": code, "name": name, "color": color,
                        "path": [[pos[s]["lon"], pos[s]["lat"]] for s in seg]})
    (APP_DATA / "lines.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="預先聚合網站用的小檔")
    ap.add_argument("--start", help="起日 YYYY-MM-DD（不給 = 全部）")
    ap.add_argument("--end", help="迄日 YYYY-MM-DD（不給 = 全部）")
    ap.add_argument("--base-only", action="store_true", help="只做基礎聚合，不重跑分析腳本")
    args = ap.parse_args()

    daily, avg = station_hourly(args.start, args.end)
    export_stations()

    # 對帳：每天明細的進站／出站總和都應等於 OD 總人次
    where, params = _where(args.start, args.end)
    r = query(f"SELECT SUM(count) AS n, COUNT(*) AS c FROM od {where}", params)
    total = int(r.loc[0, "n"])
    e, x = int(daily["entries"].sum()), int(daily["exits"].sum())
    print(f"期間：{daily['date'].min()} ～ {daily['date'].max()}，{daily['date'].nunique()} 天，{daily['station'].nunique()} 站")
    print(f"station_hour_daily：{len(daily):,} 列，{_size(APP_DATA / 'station_hour_daily.parquet')}")
    print(f"station_hour_avg  ：{len(avg):,} 列，{_size(APP_DATA / 'station_hour_avg.parquet')}")
    print(f"對帳：OD 總人次 {total:,}／進站合計 {e:,} {'✔' if e == total else '✘'}／出站合計 {x:,} {'✔' if x == total else '✘'}")
    print(avg.groupby(["year", "day_type"])["n_days"].max().unstack().to_string())
    if e != total or x != total:
        raise SystemExit("對帳不一致")

    dest = top_destinations(avg, args.start, args.end)
    print(f"station_top_dest  ：{len(dest):,} 列")
    print("summary：", export_summary(daily, total, int(r.loc[0, "c"])))
    if not args.base_only:
        run_scripts()
    check_size()


if __name__ == "__main__":
    main()
