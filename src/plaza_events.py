"""下載「臺北捷運廣場各場地活動日期及名稱」（data.gov.tw/128521），整理成一張表並對應到標準站名。

每月一個 CSV（BIG5），欄位：開始日期、結束日期、地點、活動名稱、辦理單位。
只下載 OD 資料涵蓋的月份（2017-01～2026-09），已下載的月份會跳過。

用法：.venv\\Scripts\\python.exe src/plaza_events.py
輸出：data/raw/plaza_events/YYYYMM.csv（原始，轉存 UTF-8）、data/processed/plaza_events.csv
"""
from __future__ import annotations

import io
import re
import sys
import time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).absolute().parent))
from stations import station_lines  # noqa: E402

DATASET_API = "https://data.gov.tw/api/v2/rest/dataset/128521"
ROOT = Path(__file__).absolute().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "plaza_events"
OUT = ROOT / "data" / "processed" / "plaza_events.csv"
FIRST, LAST = "201701", "202609"


def decode(b: bytes) -> str:
    for enc in ("utf-8-sig", "cp950", "big5"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("無法判斷編碼")


def to_station(place: str, names: list[str]) -> str | None:
    """地點字串 → 標準站名：取「最長的、出現在地點裡的站名」（避免「台北」先配到「台北車站」以外的站）。"""
    p = place.replace("臺", "台").replace("捷運", "")
    hits = [n for n in names if n.replace("/", "") in p or n in p]
    return max(hits, key=len) if hits else None


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    dist = requests.get(DATASET_API, timeout=60).json()["result"]["distribution"]
    frames = []
    for r in dist:
        m = re.search(r"_(\d{6})$", r["resourceDescription"])
        if not m or not (FIRST <= m.group(1) <= LAST):
            continue
        ym = m.group(1)
        path = RAW_DIR / f"{ym}.csv"
        if not path.exists():
            for i in range(3):
                try:
                    resp = requests.get(r["resourceDownloadUrl"], timeout=60)
                    resp.raise_for_status()
                    break
                except requests.RequestException:
                    if i == 2:
                        raise
                    time.sleep(2 ** i)
            path.write_text(decode(resp.content), encoding="utf-8", newline="")
            time.sleep(0.5)
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            continue
        # 部分列結尾多一個逗號（6 欄）→ 用 6 個欄名讀，多的那欄丟掉
        cols = ["開始日期", "結束日期", "地點", "活動名稱", "辦理單位", "_extra"]
        df = pd.read_csv(io.StringIO(text), dtype=str, header=None, skiprows=1, names=cols, engine="python")
        df = df.drop(columns="_extra")
        df["src_month"] = ym
        frames.append(df)

    ev = pd.concat(frames, ignore_index=True).rename(columns={
        "開始日期": "start", "結束日期": "end", "地點": "place", "活動名稱": "name", "辦理單位": "organizer"})
    for c in ["place", "name", "organizer"]:
        ev[c] = ev[c].fillna("").str.replace(r"\s+", " ", regex=True).str.strip()
    ev["start"] = pd.to_datetime(ev["start"].str.strip(), format="%Y%m%d", errors="coerce")
    ev["end"] = pd.to_datetime(ev["end"].str.strip(), format="%Y%m%d", errors="coerce")
    bad = ev["start"].isna() | ev["end"].isna()
    if bad.any():
        print(f"日期無法解析，略過 {bad.sum()} 筆")
    ev = ev[~bad].drop_duplicates(["start", "end", "place", "name"])

    names = sorted(station_lines())
    ev["station"] = ev["place"].map(lambda p: to_station(p, names))
    ev.to_csv(OUT, index=False, encoding="utf-8")

    print(f"活動 {len(ev):,} 筆（{ev['src_month'].min()}～{ev['src_month'].max()}，{ev['src_month'].nunique()} 個月）")
    print(f"對到站名 {ev['station'].notna().sum():,} 筆；對不到的地點（前 15）：")
    print(ev.loc[ev["station"].isna(), "place"].value_counts().head(15).to_string())
    print("活動最多的站：")
    print(ev["station"].value_counts().head(10).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
