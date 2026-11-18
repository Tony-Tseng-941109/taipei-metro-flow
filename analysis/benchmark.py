# %% [markdown]
# # 效能比較：CSV vs Parquet、pandas vs DuckDB
# 問題：「某站一整年的進站量」用不同方法算要多久？
# 用法：.venv\Scripts\python.exe analysis/benchmark.py --year 2025 --station 台北車站
# 只比較「CSV 與 Parquet 都有」的月份，確保兩邊算的是同一份資料。

# %% 設定
import argparse
import sys
import time
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).absolute().parent.parent if "__file__" in globals() else Path.cwd()
RAW_DIR = ROOT / "data" / "raw"
OD_DIR = ROOT / "data" / "processed" / "od"

parser = argparse.ArgumentParser()
parser.add_argument("--year", type=int, default=2025)
parser.add_argument("--station", default="台北車站")
args, _ = parser.parse_known_args()  # 在 VS Code 互動視窗執行時忽略多餘參數
YEAR, STATION = args.year, args.station


def p(path: Path) -> str:
    return path.as_posix().replace("'", "''")


# 找出 CSV 與 Parquet 都有的月份
months = []
for m in range(1, 13):
    csv_path = RAW_DIR / f"od_{YEAR}{m:02d}.csv"
    pq_files = list((OD_DIR / f"year={YEAR}" / f"month={m:02d}").glob(f"src{YEAR}{m:02d}_*.parquet"))
    if csv_path.exists() and pq_files:
        months.append(m)
if not months:
    sys.exit(f"{YEAR} 年沒有同時存在 CSV 與 Parquet 的月份")
csv_files = [RAW_DIR / f"od_{YEAR}{m:02d}.csv" for m in months]
# 「整年」以日期為準：元旦凌晨（跨年夜延長營運）的列放在前一年 12 月的檔案裡，
# Parquet 依日期分區會自動歸到該年，所以 CSV 這邊也要把前一年 12 月一起讀進來再篩日期
prev_dec = RAW_DIR / f"od_{YEAR - 1}12.csv"
if 1 in months and prev_dec.exists() and list(OD_DIR.glob(f"year={YEAR - 1}/month=12/src{YEAR - 1}12_*.parquet")):
    csv_files.insert(0, prev_dec)
DATE_PREFIX = f"{YEAR}-"
print(f"比較範圍：{YEAR} 年 {len(months)} 個月 {months}，車站：{STATION}；CSV 檔：{[f.name for f in csv_files]}")

# %% 1. 檔案大小
csv_bytes = sum(f.stat().st_size for f in csv_files)
pq_month_dirs = [OD_DIR / f"year={YEAR}" / f"month={m:02d}" for m in months]
pq_bytes = sum(f.stat().st_size for d in pq_month_dirs for f in d.glob("*.parquet"))
print(f"CSV {csv_bytes / 1024**2:,.1f} MB vs Parquet {pq_bytes / 1024**2:,.1f} MB（縮小 {csv_bytes / pq_bytes:.0f} 倍）")

# %% 2. 計時
results = []


def bench(name, fn):
    t0 = time.perf_counter()
    value = fn()
    secs = time.perf_counter() - t0
    results.append({"方法": name, "秒數": secs, "結果": int(value)})
    print(f"{name:<40} {secs:8.2f} 秒  → {int(value):,}")


def pandas_naive():
    # 最直覺的寫法：整個檔案讀進來再篩選
    total = 0
    for f in csv_files:
        df = pd.read_csv(f, encoding="utf-8-sig")
        total += df.loc[(df["進站"] == STATION) & df["日期"].str.startswith(DATE_PREFIX), "人次"].sum()
    return total


def pandas_tuned():
    # 優化過的 pandas：只讀需要的欄位（日期用來篩年份）、用 pyarrow 引擎（多執行緒）
    total = 0
    for f in csv_files:
        df = pd.read_csv(f, encoding="utf-8-sig", usecols=["日期", "進站", "人次"], engine="pyarrow",
                         dtype={"日期": str})
        total += df.loc[(df["進站"] == STATION) & df["日期"].str.startswith(DATE_PREFIX), "人次"].sum()
    return total


def duckdb_csv():
    # 同樣是 DuckDB，但直接查 CSV：可以分辨「引擎」與「檔案格式」各自的貢獻
    files = ", ".join(f"'{p(f)}'" for f in csv_files)
    sql = f"SELECT SUM(人次) FROM read_csv([{files}], header=true) WHERE 進站 = ? AND year(日期) = ?"
    return duckdb.execute(sql, [STATION, YEAR]).fetchall()[0][0]


def duckdb_parquet():
    # 分區裁剪：WHERE year = … 讓 DuckDB 只打開該年的資料夾；欄式儲存：只讀 origin、count 兩欄
    sql = f"""
        SELECT SUM(count) FROM read_parquet('{p(OD_DIR)}/*/*/*.parquet', hive_partitioning = true)
        WHERE year = ? AND origin = ? AND month IN ({", ".join(f"'{m:02d}'" for m in months)})
    """
    return duckdb.execute(sql, [YEAR, STATION]).fetchall()[0][0]


duckdb.execute("SET enable_progress_bar = false")
bench("pandas 讀 CSV（全部欄位）", pandas_naive)
bench("pandas 讀 CSV（usecols + pyarrow）", pandas_tuned)
bench("DuckDB 查 CSV", duckdb_csv)
bench("DuckDB 查 Parquet（第 1 次）", duckdb_parquet)
bench("DuckDB 查 Parquet（第 2 次，檔案已在快取）", duckdb_parquet)

# %% 3. 結果
df = pd.DataFrame(results)
assert df["結果"].nunique() == 1, f"各方法結果不一致：{df['結果'].tolist()}"
base = df.loc[0, "秒數"]
df["相對 pandas 原始寫法"] = (base / df["秒數"]).map(lambda x: f"快 {x:,.0f} 倍" if x >= 1.5 else "—")
print(f"\n各方法結果一致：{STATION} {YEAR} 年（{len(months)} 個月）進站 {df.loc[0, '結果']:,} 人次\n")
print("| 方法 | 秒數 | 相對 pandas 原始寫法 |")
print("|---|---:|---|")
for _, r in df.iterrows():
    print(f"| {r['方法']} | {r['秒數']:.2f} | {r['相對 pandas 原始寫法']} |")
