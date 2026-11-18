"""DuckDB 查詢入口：讓分析腳本與網站用 SQL 查 Parquet。

用法：
    from db import query
    df = query("SELECT origin, SUM(count) AS n FROM od WHERE year = 2025 GROUP BY 1 ORDER BY 2 DESC")

可用的資料表（view）：
    od             OD 流量（date, hour, origin, destination, count, weekday, is_weekend, is_holiday, year, month）
    holidays       辦公日曆（date, is_holiday, note）
    station_alias  站名對照（raw_name → std_name）

小技巧：WHERE 條件寫 year / month 時，DuckDB 只會讀相符的資料夾（分區裁剪），查詢會快很多。
"""
from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).absolute().parent.parent
PROC_DIR = ROOT / "data" / "processed"

_con: duckdb.DuckDBPyConnection | None = None


def _p(p: Path) -> str:
    return p.as_posix().replace("'", "''")


def get_connection() -> duckdb.DuckDBPyConnection:
    """建立（或重複使用）一個 DuckDB 連線，並註冊 view。"""
    global _con
    if _con is None:
        _con = duckdb.connect()
        _con.execute("SET enable_progress_bar = false")
        od_glob = _p(PROC_DIR / "od") + "/*/*/*.parquet"
        # 資料夾 month=09 會被讀成字串，這裡統一轉成整數
        _con.execute(f"""
            CREATE VIEW od AS
            SELECT * REPLACE (CAST(year AS SMALLINT) AS year, CAST(month AS TINYINT) AS month)
            FROM read_parquet('{od_glob}', hive_partitioning = true)
        """)
        _con.execute(f"""
            CREATE VIEW holidays AS
            SELECT CAST(date AS DATE) AS date, CAST(is_holiday AS BOOLEAN) AS is_holiday, note
            FROM read_csv('{_p(PROC_DIR / 'holidays.csv')}', header = true, all_varchar = true)
        """)
        _con.execute(f"""
            CREATE VIEW station_alias AS
            SELECT * FROM read_csv('{_p(PROC_DIR / 'station_alias.csv')}', header = true)
        """)
    return _con


def query(sql: str, params: list | None = None) -> pd.DataFrame:
    """執行 SQL，回傳 pandas DataFrame。"""
    return get_connection().execute(sql, params or []).df()


if __name__ == "__main__":
    print(query("SELECT year, month, COUNT(*) AS rows, SUM(count) AS trips FROM od GROUP BY ALL ORDER BY ALL"))
