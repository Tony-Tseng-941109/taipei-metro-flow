"""把原始 OD CSV 逐月清理、轉成分區 Parquet。

全程用 DuckDB 處理（一次一個月，不用 pandas 載入整個檔案）：
  1. 欄位改英文、去空白、轉型態
  2. 站名依 data/processed/station_alias.csv 標準化
  3. 加上 year, month, weekday, is_weekend, is_holiday
  4. 輸出 data/processed/od/year=YYYY/month=MM/srcYYYYMM_0.parquet
     （分區依「該列的日期」；檔名前綴是來源檔月份，跨月份的列不會互相覆蓋）
  5. 驗證轉換前後的列數與人次總和一致

用法：
    .venv\\Scripts\\python.exe src/build_parquet.py --ym 202609
    .venv\\Scripts\\python.exe src/build_parquet.py --all
    .venv\\Scripts\\python.exe src/build_parquet.py --start 202501 --end 202512
前置：先執行 src/holidays.py、src/stations.py
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).absolute().parent.parent
RAW_DIR = ROOT / "data" / "raw"
PROC_DIR = ROOT / "data" / "processed"
OD_DIR = PROC_DIR / "od"
ALIAS_PATH = PROC_DIR / "station_alias.csv"
HOLIDAY_PATH = PROC_DIR / "holidays.csv"


def sql_path(p: Path) -> str:
    """DuckDB 的 SQL 字串裡用正斜線，避免 Windows 反斜線被當成跳脫字元。"""
    return p.as_posix().replace("'", "''")


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    con.execute(f"""
        CREATE TABLE alias AS
        SELECT raw_name, std_name FROM read_csv('{sql_path(ALIAS_PATH)}', header = true, all_varchar = true)
    """)
    con.execute(f"""
        CREATE TABLE holidays AS
        SELECT CAST(date AS DATE) AS date, CAST(is_holiday AS BOOLEAN) AS is_holiday
        FROM read_csv('{sql_path(HOLIDAY_PATH)}', header = true, all_varchar = true)
    """)
    return con


def build_month(con: duckdb.DuckDBPyConnection, ym: str) -> dict:
    src = RAW_DIR / f"od_{ym}.csv"
    if not src.exists():
        raise FileNotFoundError(src)
    t0 = time.time()

    # 原始檔一律先當字串讀，自己控制轉型（避免「08」被自動轉成數字、或型態猜錯）
    con.execute(f"""
        CREATE OR REPLACE TEMP VIEW raw AS
        SELECT * FROM read_csv('{sql_path(src)}', header = true, all_varchar = true)
    """)
    raw_cols = [r[0] for r in con.execute("DESCRIBE raw").fetchall()]
    if raw_cols != ["日期", "時段", "進站", "出站", "人次"]:
        raise ValueError(f"{ym} 欄位不符：{raw_cols}")

    # 檢查：站名都在對照表裡、日期都在假日表裡
    unknown = con.execute("""
        SELECT DISTINCT n FROM (SELECT trim(進站) AS n FROM raw UNION SELECT trim(出站) FROM raw)
        WHERE n NOT IN (SELECT raw_name FROM alias)
    """).fetchall()
    if unknown:
        raise ValueError(f"{ym} 有對照表沒有的站名：{[u[0] for u in unknown]}（請先重跑 src/stations.py）")

    con.execute("""
        CREATE OR REPLACE TEMP TABLE clean AS
        WITH typed AS (
            SELECT
                CAST(trim(日期) AS DATE)      AS date,
                CAST(trim(時段) AS UTINYINT)  AS hour,
                ao.std_name                   AS origin,
                ad.std_name                   AS destination,
                CAST(trim(人次) AS INTEGER)   AS count
            FROM raw
            JOIN alias ao ON ao.raw_name = trim(raw.進站)
            JOIN alias ad ON ad.raw_name = trim(raw.出站)
        )
        SELECT
            date, hour, origin, destination,
            -- 若兩個原始站名對應到同一標準名，可能出現同一組合兩列，這裡加總合併
            CAST(SUM(count) AS INTEGER)              AS count,
            CAST(isodow(date) AS UTINYINT)           AS weekday,      -- 1=週一 … 7=週日
            isodow(date) >= 6                        AS is_weekend,
            year(date)::VARCHAR                      AS year,         -- 分區用
            lpad(month(date)::VARCHAR, 2, '0')       AS month         -- 分區用，補零成 01～12
        FROM typed
        GROUP BY date, hour, origin, destination
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE clean2 AS
        SELECT c.date, c.hour, c.origin, c.destination, c.count, c.weekday, c.is_weekend,
               h.is_holiday, c.year, c.month
        FROM clean c LEFT JOIN holidays h USING (date)
        ORDER BY c.date, c.hour, c.origin, c.destination   -- 排序讓相似的值相鄰，壓縮率更好
    """)
    no_holiday = con.execute("SELECT COUNT(*) FROM clean2 WHERE is_holiday IS NULL").fetchall()[0][0]
    if no_holiday:
        raise ValueError(f"{ym} 有 {no_holiday} 列的日期不在假日表內")

    # 先刪掉這個來源月份舊的輸出（可重複執行）
    for old in OD_DIR.glob(f"year=*/month=*/src{ym}_*.parquet"):
        old.unlink()
    OD_DIR.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        COPY clean2 TO '{sql_path(OD_DIR)}' (
            FORMAT parquet, COMPRESSION zstd,
            PARTITION_BY (year, month), FILENAME_PATTERN 'src{ym}_{{i}}',
            OVERWRITE_OR_IGNORE
        )
    """)

    # 驗證：原始 vs 輸出的列數、人次總和
    raw_n, raw_sum = con.execute("SELECT COUNT(*), SUM(CAST(trim(人次) AS BIGINT)) FROM raw").fetchall()[0]
    out_files = sorted(OD_DIR.glob(f"year=*/month=*/src{ym}_*.parquet"))
    file_list = ", ".join(f"'{sql_path(p)}'" for p in out_files)
    out_n, out_sum = con.execute(
        f"SELECT COUNT(*), SUM(count) FROM read_parquet([{file_list}])"
    ).fetchall()[0]
    merged = raw_n - out_n
    ok = raw_sum == out_sum and merged >= 0
    result = {
        "ym": ym, "raw_rows": raw_n, "out_rows": out_n, "merged_rows": merged,
        "raw_sum": raw_sum, "out_sum": out_sum, "ok": ok,
        "csv_mb": src.stat().st_size / 1024**2,
        "parquet_mb": sum(p.stat().st_size for p in out_files) / 1024**2,
        "files": [p.relative_to(OD_DIR).as_posix() for p in out_files],
        "secs": time.time() - t0,
    }
    if not ok:
        raise ValueError(f"{ym} 驗證失敗：{result}")
    return result


def list_months(args) -> list[str]:
    yms = sorted(re.search(r"od_(\d{6})", p.name).group(1) for p in RAW_DIR.glob("od_*.csv"))
    if args.ym:
        return [args.ym]
    return [ym for ym in yms if (not args.start or ym >= args.start) and (not args.end or ym <= args.end)]


def main() -> int:
    p = argparse.ArgumentParser(description="OD CSV → 分區 Parquet")
    p.add_argument("--ym", help="只處理單一月份 YYYYMM")
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--all", action="store_true", help="處理 data/raw 內所有月份")
    args = p.parse_args()
    if not (args.ym or args.start or args.end or args.all):
        p.error("請指定 --ym、--start/--end 或 --all")

    con = connect()
    months = list_months(args)
    print(f"要處理 {len(months)} 個月份")
    failed = []
    for ym in months:
        try:
            r = build_month(con, ym)
            print(
                f"✔ {ym}：{r['raw_rows']:,} 列 → {r['out_rows']:,} 列（合併 {r['merged_rows']}），"
                f"人次 {r['raw_sum']:,} = {r['out_sum']:,}；"
                f"CSV {r['csv_mb']:.0f} MB → Parquet {r['parquet_mb']:.1f} MB"
                f"（{r['csv_mb'] / r['parquet_mb']:.1f} 倍），{r['secs']:.0f} 秒；{r['files']}"
            )
        except Exception as e:
            print(f"✘ {ym}：{e}", file=sys.stderr)
            failed.append(ym)
    if failed:
        print(f"失敗：{failed}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
