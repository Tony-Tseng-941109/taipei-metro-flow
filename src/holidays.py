"""下載「中華民國政府行政機關辦公日曆表」並整理成單一日曆檔。

資料來源：政府資料開放平台 https://data.gov.tw/dataset/14718 （人事行政總處提供）
每年一個 CSV，欄位：西元日期(YYYYMMDD), 星期, 是否放假(0=上班, 2=放假), 備註

用法：.venv\\Scripts\\python.exe src/holidays.py
輸出：
  data/raw/holidays/roc_NNN.csv     各年度原始檔
  data/processed/holidays.csv       date, is_holiday, note（2017 起每天一列）

注意：
  - 「放假」包含一般週末、國定假日、補假；週六補班日 is_holiday = False
  - 颱風假是臨時宣布的，不在這份日曆裡
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

import pandas as pd
import requests

DATASET_API = "https://data.gov.tw/api/v2/rest/dataset/14718"
ROOT = Path(__file__).absolute().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "holidays"
OUT = ROOT / "data" / "processed" / "holidays.csv"
FIRST_ROC_YEAR = 106  # 2017 年，OD 資料的起始年


def decode(b: bytes) -> str:
    """部分年度是 UTF-8（帶 BOM），部分是 BIG5，依序嘗試。"""
    for enc in ("utf-8-sig", "big5", "cp950"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("無法判斷編碼")


def pick_resources(dist: list[dict]) -> dict[int, dict]:
    """每個民國年挑一個資源：排除 Google 行事曆格式；有「更新」版就用更新版。"""
    chosen: dict[int, dict] = {}
    for r in dist:
        desc = r["resourceDescription"]
        m = re.match(r"^(\d+)年中華民國政府行政機關辦公日曆表(.*)$", desc)
        if not m or "Google" in desc or r["resourceFormat"].upper() != "CSV":
            continue
        year, suffix = int(m.group(1)), m.group(2)
        if year < FIRST_ROC_YEAR:
            continue
        if year not in chosen or "更新" in suffix:
            chosen[year] = r
    return dict(sorted(chosen.items()))


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    dist = requests.get(DATASET_API, timeout=60).json()["result"]["distribution"]
    resources = pick_resources(dist)

    frames = []
    for roc, r in resources.items():
        path = RAW_DIR / f"roc_{roc}.csv"
        resp = requests.get(r["resourceDownloadUrl"], timeout=60)
        resp.raise_for_status()
        text = decode(resp.content)
        path.write_text(text, encoding="utf-8", newline="")  # 統一存成 UTF-8
        df = pd.read_csv(io.StringIO(text), dtype=str).rename(columns=lambda c: c.strip())
        df = df.rename(columns={"西元日期": "date", "是否放假": "flag", "備註": "note"})
        df["date"] = pd.to_datetime(df["date"].str.strip(), format="%Y%m%d")
        bad = set(df["flag"].str.strip()) - {"0", "2"}
        if bad:
            raise ValueError(f"{roc} 年「是否放假」出現未知值 {bad}")
        df["is_holiday"] = df["flag"].str.strip() == "2"
        df["note"] = df["note"].fillna("").str.strip()
        frames.append(df[["date", "is_holiday", "note"]])
        print(f"{roc} 年（{roc + 1911}）：{len(df)} 天，放假 {df['is_holiday'].sum()} 天　← {r['resourceDescription']}")

    cal = pd.concat(frames).sort_values("date")
    dup = cal["date"].duplicated().sum()
    if dup:
        raise ValueError(f"日期重複 {dup} 筆")
    # 檢查日期是否連續（沒有缺年或缺日）
    full = pd.date_range(cal["date"].min(), cal["date"].max())
    missing = full.difference(cal["date"])
    if len(missing):
        raise ValueError(f"缺少 {len(missing)} 天，例如 {missing[:5].date.tolist()}")

    cal.to_csv(OUT, index=False, date_format="%Y-%m-%d")
    print(f"\n輸出 {OUT.relative_to(ROOT)}：{cal['date'].min().date()} ～ {cal['date'].max().date()}，共 {len(cal)} 天")
    return 0


if __name__ == "__main__":
    sys.exit(main())
