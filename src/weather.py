"""中央氣象署 CODiS 逐時觀測（氣溫、降水量）：下載雙北測站並整理成 data/processed/weather.parquet。

資料來源：CODiS 氣候觀測資料查詢服務 https://codis.cwa.gov.tw/StationData
  - 網頁本身用的 API：POST https://codis.cwa.gov.tw/api/station
    type=report_date（逐時）, stn_type=cwb（署屬有人站，46 開頭）或 auto_C0（自動站，C0 開頭）,
    stn_ID, start=YYYY-MM-01T00:00:00, end=YYYY-MM-最後一天T23:59:59 → 一次回傳一整個月的逐時資料
  - 測站清單：GET https://codis.cwa.gov.tw/api/station_list
  - 非公開文件的介面：每次請求間隔 1 秒，已下載的月份不重抓
  - 中興大學「氣象觀測資料下載器」（mycolab.pp.nchu.edu.tw/historical_weather）可一次下載整年，
    但只有署屬站，沒有自動站，所以這裡直接用 CODiS

測站：經緯度在雙北捷運範圍內（24.93～25.20N、121.38～121.65E）、海拔 < 150 m、
      2017-01～2026-09 期間有營運的署屬站與自動氣象站（排除離捷運站太遠的八里、淡水觀海、深坑、山佳）

時間：CODiS 的 DataTime 是「觀測時刻」，逐時降水量是「前 1 小時」的累積（09:00 的雨量 = 08:00～09:00 下的雨）
      → 本檔一律換成「時段起點」：time = DataTime − 1 小時，與捷運「08 時 = 08:00～08:59」對齊
      氣溫用該時段結束時刻（DataTime）的瞬時值

用法：
    .venv\\Scripts\\python.exe src/weather.py download     # 下載（可中斷，重跑會跳過已下載的月份）
    .venv\\Scripts\\python.exe src/weather.py build        # 整理成 parquet ＋ 捷運站對應
輸出：
    data/raw/weather/codis/station_list.json、data/raw/weather/codis/<站號>/<YYYYMM>.json.gz（原始回應）
    data/processed/weather_stations.csv   測站清單
    data/processed/weather.parquet        測站 × 逐時（見 CLAUDE.md「資料」段落）
    data/processed/weather_mrt.parquet    捷運站 × 逐時：該時段「有資料的最近測站」的雨量與氣溫
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).absolute().parent.parent
RAW = ROOT / "data" / "raw" / "weather" / "codis"
PROC = ROOT / "data" / "processed"
API = "https://codis.cwa.gov.tw/api/station"
LIST_API = "https://codis.cwa.gov.tw/api/station_list"
START, END = "2017-01", "2026-09"
BOX = dict(lat=(24.93, 25.20), lon=(121.38, 121.65))
MAX_ALT = 150
EXCLUDE = {"C0AD10", "C0AJ30", "C0AD20", "C0AH80", "C0A520"}  # 八里、淡水觀海、深坑×2、山佳：最近的捷運站都不是它
SLEEP = 1.0
HEADERS = {"User-Agent": "Mozilla/5.0 (course project; MRT ridership analysis)"}


# ---------------------------------------------------------------- 測站清單
def station_list(refresh: bool = False) -> pd.DataFrame:
    path = RAW / "station_list.json"
    RAW.mkdir(parents=True, exist_ok=True)
    if refresh or not path.exists():
        r = requests.get(LIST_API, headers=HEADERS, timeout=60)
        r.raise_for_status()
        path.write_text(r.text, encoding="utf-8")
    j = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    for g in j["data"]:
        kind = g["stationAttribute"]
        if kind not in ("cwb", "auto"):
            continue
        for s in g["item"]:
            sid = s["stationID"]
            if kind == "auto" and not sid.startswith("C0"):   # C1 是雨量站（沒有氣溫）
                continue
            rows.append({
                "station_id": sid, "name": s["stationName"], "kind": kind,
                "stn_type": "cwb" if kind == "cwb" else "auto_C0",
                "lat": float(s["latitude"]), "lon": float(s["longitude"]), "altitude": float(s["altitude"]),
                "start": s["stationStartDate"], "end": s["stationEndDate"] or "", "address": s.get("address", ""),
            })
    st = pd.DataFrame(rows)
    end = st["end"].replace("", "9999-12-31")
    keep = (st["lat"].between(*BOX["lat"]) & st["lon"].between(*BOX["lon"]) & (st["altitude"] < MAX_ALT)
            & (st["start"] <= f"{END}-31") & (end >= f"{START}-01") & ~st["station_id"].isin(EXCLUDE))
    return st[keep].sort_values(["kind", "station_id"], ascending=[False, True]).reset_index(drop=True)


def months_for(row) -> list[str]:
    s = max(START, row["start"][:7])
    e = min(END, (row["end"] or "9999-12")[:7])
    return [p.strftime("%Y%m") for p in pd.period_range(s, e, freq="M")]


# ---------------------------------------------------------------- 下載
def fetch_month(sid: str, stn_type: str, ym: str) -> bytes:
    p = pd.Period(f"{ym[:4]}-{ym[4:]}", freq="M")
    data = {"type": "report_date", "stn_type": stn_type, "stn_ID": sid,
            "start": f"{p.start_time:%Y-%m-%d}T00:00:00", "end": f"{p.end_time:%Y-%m-%d}T23:59:59", "more": ""}
    for i in range(4):
        try:
            r = requests.post(API, data=data, headers=HEADERS, timeout=90)
            r.raise_for_status()
            j = r.json()
            if j.get("code") != 200:
                raise ValueError(f"API 回傳 code={j.get('code')} {j.get('message')}")
            return r.content
        except (requests.RequestException, ValueError) as e:
            if i == 3:
                raise
            wait = 3 * 2 ** i
            print(f"  {sid} {ym} 失敗（{e}），{wait} 秒後重試", flush=True)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def download() -> None:
    st = station_list(refresh=True)
    st.to_csv(PROC / "weather_stations.csv", index=False, encoding="utf-8")
    jobs = [(r["station_id"], r["stn_type"], ym) for _, r in st.iterrows() for ym in months_for(r)]
    todo = [j for j in jobs if not (RAW / j[0] / f"{j[2]}.json.gz").exists()]
    print(f"{len(st)} 站、{len(jobs)} 個站月，尚未下載 {len(todo)} 個", flush=True)
    t0, n_empty = time.time(), 0
    for k, (sid, stn_type, ym) in enumerate(todo, 1):
        content = fetch_month(sid, stn_type, ym)
        if not json.loads(content)["data"]:
            n_empty += 1
        out = RAW / sid / f"{ym}.json.gz"
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part")
        tmp.write_bytes(gzip.compress(content))
        tmp.replace(out)
        if k % 50 == 0 or k == len(todo):
            el = time.time() - t0
            print(f"  {k}/{len(todo)}（{sid} {ym}）已 {el / 60:.1f} 分，預估剩 {el / k * (len(todo) - k) / 60:.0f} 分，空月 {n_empty}", flush=True)
        time.sleep(SLEEP)
    print("下載完成", flush=True)


# ---------------------------------------------------------------- 整理
TRACE = -9.8            # 降水量「T 微量（< 0.5 mm）」在 API 中的數值
MAX_KM = 8.0            # 捷運站對應測站的最遠距離


def parse_month(path: Path, sid: str) -> list[dict]:
    j = json.loads(gzip.decompress(path.read_bytes()))
    rows = []
    for d in (j["data"][0]["dts"] if j["data"] else []):
        p = d.get("Precipitation", {}) or {}
        t = d.get("AirTemperature", {}) or {}
        rows.append({"station_id": sid, "obs_time": d["DataTime"],
                     "precip_raw": p.get("Accumulation"), "temp_raw": t.get("Instantaneous")})
    return rows


def clean(df: pd.DataFrame) -> pd.DataFrame:
    """特殊代碼：T 微量 → 0 mm 並標 trace；其餘負值（≤ -99，例如 -9991 儀器故障、-9996 累積於後、-9997 不明、
    -9998/-9999 無觀測）一律當缺值，原始代碼保留在 precip_code / temp_code。"""
    # 觀測時刻：「23:59:00」是 CODiS 的 24:00（隔天 0 點）
    t = pd.to_datetime(df["obs_time"])
    t = t.where(t.dt.minute != 59, t.dt.floor("h") + pd.Timedelta(hours=1))
    df["time"] = t - pd.Timedelta(hours=1)          # 時段起點
    p = pd.to_numeric(df["precip_raw"], errors="coerce")
    df["precip_trace"] = p == TRACE
    df["precip_code"] = p.where(p < 0).where(p != TRACE).astype("float32")
    df["precip"] = p.where(p >= 0).astype("float32")
    df.loc[df["precip_trace"], "precip"] = 0.0
    tt = pd.to_numeric(df["temp_raw"], errors="coerce")
    bad_t = (tt < -30) | (tt > 45)
    df["temp_code"] = tt.where(bad_t).astype("float32")
    df["temp"] = tt.where(~bad_t).astype("float32")
    # 合理範圍檢查：時雨量 > 150 mm 視為異常
    df.loc[df["precip"] > 150, ["precip"]] = np.nan
    # 實際出現的代碼（2017～2026 雙北 25 站）：降水 -999.5、-999.6，氣溫 -99.5、-99.7
    # （CODiS 說明文件只列符號 T、x、&、--，沒有列數值代碼 → 除了 -9.8＝T 以外一律當缺值）
    unknown = set(np.round(df["precip_code"].dropna().unique(), 1)) - {-999.5, -999.6, -9991, -9995, -9996, -9997, -9998, -9999}
    if unknown:
        print(f"注意：出現未列出的降水代碼 {sorted(unknown)}（一律當缺值）")
    return df


def haversine(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * np.arcsin(np.sqrt(a))


def build() -> None:
    st = pd.read_csv(PROC / "weather_stations.csv", dtype={"station_id": str})
    rows = []
    for sid in st["station_id"]:
        for f in sorted((RAW / sid).glob("*.json.gz")):
            rows += parse_month(f, sid)
    df = clean(pd.DataFrame(rows))
    df = df.drop_duplicates(["station_id", "time"]).sort_values(["station_id", "time"])
    df["date"] = df["time"].dt.date
    df["hour"] = df["time"].dt.hour.astype("int8")
    out = df[["station_id", "time", "date", "hour", "precip", "precip_trace", "temp", "precip_code", "temp_code"]]
    out.to_parquet(PROC / "weather.parquet", index=False)

    print(f"weather.parquet：{len(out):,} 列，{out['station_id'].nunique()} 站，{out['time'].min()} ～ {out['time'].max()}")
    s = out.groupby("station_id").agg(n=("time", "size"), precip_na=("precip", lambda x: x.isna().mean()),
                                      temp_na=("temp", lambda x: x.isna().mean()), trace=("precip_trace", "mean"),
                                      rain_h=("precip", lambda x: (x >= 0.5).mean()))
    print(st.set_index("station_id")[["name", "start", "end"]].join(s).to_string(float_format=lambda v: f"{v:.3f}"))
    print("降水特殊代碼：", out["precip_code"].value_counts().to_dict(), "；氣溫特殊代碼：", out["temp_code"].value_counts().to_dict())

    # ---------------- 捷運站 × 逐時：該時段有資料的最近測站
    mrt = pd.read_csv(ROOT / "data" / "processed" / "stations.csv")
    km = haversine(mrt["lat"].to_numpy()[:, None], mrt["lon"].to_numpy()[:, None],
                   st["lat"].to_numpy()[None, :], st["lon"].to_numpy()[None, :])
    times = pd.date_range(f"{START}-01", pd.Period(END, freq="M").end_time.floor("h"), freq="h")
    P = out.pivot(index="time", columns="station_id", values="precip").reindex(index=times, columns=st["station_id"])
    T = out.pivot(index="time", columns="station_id", values="temp").reindex(index=times, columns=st["station_id"])
    sids = st["station_id"].to_numpy()
    parts = []
    for i, name in enumerate(mrt["station_name"]):
        order = np.argsort(km[i])
        order = order[km[i][order] <= MAX_KM]
        res = {"time": times, "station_name": name}
        for col, M in (("precip", P), ("temp", T)):
            A = M.to_numpy()[:, order]
            ok = ~np.isnan(A)
            j = ok.argmax(axis=1)
            has = ok.any(axis=1)
            res[col] = np.where(has, A[np.arange(len(A)), j], np.nan).astype("float32")
            res[f"{col}_station"] = np.where(has, sids[order][j], "")
            res[f"{col}_km"] = np.where(has, km[i][order][j], np.nan).astype("float32")
        parts.append(pd.DataFrame(res))
    wm = pd.concat(parts, ignore_index=True)
    wm["station_name"] = wm["station_name"].astype("category")
    wm.to_parquet(PROC / "weather_mrt.parquet", index=False)
    print(f"weather_mrt.parquet：{len(wm):,} 列；雨量缺值 {wm['precip'].isna().mean():.2%}、氣溫缺值 {wm['temp'].isna().mean():.2%}；"
          f"對應距離中位數 {wm['precip_km'].median():.2f} km、最大 {wm['precip_km'].max():.2f} km")


def main() -> int:
    ap = argparse.ArgumentParser(description="CODiS 逐時觀測下載與整理")
    ap.add_argument("action", choices=["download", "build", "list"])
    a = ap.parse_args()
    PROC.mkdir(parents=True, exist_ok=True)
    if a.action == "list":
        st = station_list(refresh=True)
        st["months"] = st.apply(lambda r: len(months_for(r)), axis=1)
        print(st[["station_id", "name", "kind", "start", "end", "altitude", "months"]].to_string())
        print(f"合計 {len(st)} 站、{st['months'].sum()} 個站月")
    elif a.action == "download":
        download()
    else:
        build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
