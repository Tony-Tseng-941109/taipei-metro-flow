"""預先聚合：把 OD 明細縮成網站用的小檔，存到 app/data/（進 git）。

為什麼要預先算：網站每次互動若都去掃上億列的 OD 明細會很慢，而且部署時沒有 data/processed。
先把「網站需要的粒度」算好存成小檔，網頁只讀小檔。

用法：
    .venv\\Scripts\\python.exe src/precompute.py                 # 全部資料
    .venv\\Scripts\\python.exe src/precompute.py --start 2025-01-01 --end 2025-12-31

輸出（app/data/）：
    station_hour_daily.parquet  date, hour, station, entries, exits        每站 × 每小時 × 每天
    station_hour_avg.parquet    year, day_type, hour, station, entries, exits, n_days
                                每站 × 每小時 × 工作日／放假日 的「平均每日人次」，依年份分開
    stations.csv                station_name, lines, lat, lon（從 data/processed 複製，網站不依賴 data/processed）
    lines.json                  各路線的名稱、代表色、車站座標序列（畫路線用）

名詞：工作日 = is_holiday 為 False（含週六補班），放假日 = True，與 src/analysis.py 相同。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).absolute().parent))
from analysis import _where  # noqa: E402  日期條件（含分區裁剪）沿用同一套寫法
from db import query  # noqa: E402
from stations import LINES, STATIONS_PATH  # noqa: E402

ROOT = Path(__file__).absolute().parent.parent
APP_DATA = ROOT / "app" / "data"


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

    # 平均：分母是「該年該類日子的天數」，用全系統的日期算（某站某時段沒人搭也算一天）
    dwhere, dparams = _where(start, end)
    days = query(f"""
        SELECT DISTINCT date, is_holiday FROM od {dwhere}
    """, dparams)
    days["date"] = pd.to_datetime(days["date"]).dt.date
    days["year"] = pd.to_datetime(days["date"]).dt.year.astype("int16")
    days["day_type"] = days["is_holiday"].map({False: "工作日", True: "放假日"})
    n_days = days.groupby(["year", "day_type"]).size().rename("n_days").reset_index()

    d = daily.merge(days[["date", "year", "day_type"]], on="date")
    avg = (d.groupby(["year", "day_type", "hour", "station"], observed=True)[["entries", "exits"]]
           .sum().reset_index().merge(n_days, on=["year", "day_type"]))
    avg["entries"] = (avg["entries"] / avg["n_days"]).astype("float32")
    avg["exits"] = (avg["exits"] / avg["n_days"]).astype("float32")
    avg["n_days"] = avg["n_days"].astype("int16")

    APP_DATA.mkdir(parents=True, exist_ok=True)
    daily.to_parquet(APP_DATA / "station_hour_daily.parquet", index=False)
    avg.to_parquet(APP_DATA / "station_hour_avg.parquet", index=False)
    return daily, avg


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
    args = ap.parse_args()

    daily, avg = station_hourly(args.start, args.end)
    export_stations()

    # 對帳：每天明細的進站／出站總和都應等於 OD 總人次
    where, params = _where(args.start, args.end)
    total = int(query(f"SELECT SUM(count) AS n FROM od {where}", params).loc[0, "n"])
    e, x = int(daily["entries"].sum()), int(daily["exits"].sum())
    print(f"期間：{daily['date'].min()} ～ {daily['date'].max()}，{daily['date'].nunique()} 天，{daily['station'].nunique()} 站")
    print(f"station_hour_daily：{len(daily):,} 列，{_size(APP_DATA / 'station_hour_daily.parquet')}")
    print(f"station_hour_avg  ：{len(avg):,} 列，{_size(APP_DATA / 'station_hour_avg.parquet')}")
    print(f"對帳：OD 總人次 {total:,}／進站合計 {e:,} {'✔' if e == total else '✘'}／出站合計 {x:,} {'✔' if x == total else '✘'}")
    print(avg.groupby(["year", "day_type"])["n_days"].first().to_string())
    if e != total or x != total:
        raise SystemExit("對帳不一致")


if __name__ == "__main__":
    main()
