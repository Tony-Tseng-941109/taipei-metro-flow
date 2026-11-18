"""常用分析查詢：分析腳本與 Streamlit 網站共用。

所有函式只負責「算」並回傳 pandas DataFrame，不畫圖。
日期參數接受 'YYYY-MM-DD' 字串或 date；不給就是全部資料。

名詞約定：
  工作日 = is_holiday 為 False（含週六補班日）
  放假日 = is_holiday 為 True（週末、國定假日、補假）
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from db import query

WEEKDAY_NAMES = ["一", "二", "三", "四", "五", "六", "日"]


def _where(start=None, end=None, extra: str | None = None) -> tuple[str, list]:
    """組出日期範圍的 WHERE 子句。同時加上 year 條件，讓 DuckDB 做分區裁剪（只讀需要的年份資料夾）。"""
    conds, params = [], []
    if start:
        start = pd.Timestamp(start).date()
        conds += ["date >= ?", "year >= ?"]
        params += [start, start.year]
    if end:
        end = pd.Timestamp(end).date()
        conds += ["date <= ?", "year <= ?"]
        params += [end, end.year]
    if extra:
        conds.append(extra)
    return ("WHERE " + " AND ".join(conds)) if conds else "", params


def data_range() -> tuple[dt.date, dt.date]:
    """資料涵蓋的第一天與最後一天。"""
    r = query("SELECT MIN(date) AS a, MAX(date) AS b FROM od")
    return r.loc[0, "a"].date(), r.loc[0, "b"].date()


def daily_total(start=None, end=None) -> pd.DataFrame:
    """全系統每日總運量。欄位：date, trips, weekday, is_weekend, is_holiday, note"""
    where, params = _where(start, end)
    df = query(f"""
        SELECT date, SUM(count) AS trips, ANY_VALUE(weekday) AS weekday,
               ANY_VALUE(is_weekend) AS is_weekend, ANY_VALUE(od.is_holiday) AS is_holiday
        FROM od {where}
        GROUP BY date ORDER BY date
    """, params)
    notes = query("SELECT date, note FROM holidays")
    df = df.merge(notes, on="date", how="left")
    df["note"] = df["note"].fillna("")
    df["trips"] = df["trips"].astype("int64")
    return df


def hourly_profile(station: str | None = None, direction: str = "origin", start=None, end=None) -> pd.DataFrame:
    """24 小時運量曲線：工作日 vs 放假日，每個時段的「平均每日人次」。

    station=None 代表全系統；direction='origin' 看進站、'destination' 看出站。
    回傳欄位：hour, day_type（工作日／放假日）, avg_trips, n_days
    停駛時段（02～04）不會出現在結果中。
    """
    if direction not in ("origin", "destination"):
        raise ValueError("direction 只能是 'origin' 或 'destination'")
    extra = f"{direction} = ?" if station else None
    where, params = _where(start, end, extra)
    if station:
        params.append(station)
    # 分母 = 該類日子的天數（用全系統的日期算，避免某站某天剛好沒人時少算一天）
    dwhere, dparams = _where(start, end)
    return query(f"""
        WITH days AS (
            SELECT is_holiday, COUNT(DISTINCT date) AS n_days FROM od {dwhere} GROUP BY is_holiday
        ),
        h AS (
            SELECT hour, od.is_holiday, SUM(count) AS trips FROM od {where} GROUP BY ALL
        )
        SELECT h.hour, CASE WHEN h.is_holiday THEN '放假日' ELSE '工作日' END AS day_type,
               h.trips / d.n_days AS avg_trips, d.n_days
        FROM h JOIN days d USING (is_holiday)
        ORDER BY day_type, hour
    """, dparams + params)


def station_ranking(start=None, end=None) -> pd.DataFrame:
    """各站進站、出站總人次與平均每日人次，依進出合計排序。
    欄位：station, entries, exits, total, entries_per_day, exits_per_day
    注意：2023-05-23 起環狀線車站沒有出站資料（官方說明），這些站的 exits 會偏低。
    """
    where, params = _where(start, end)
    return query(f"""
        WITH n AS (SELECT COUNT(DISTINCT date) AS n_days FROM od {where}),
        e AS (SELECT origin AS station, SUM(count) AS entries FROM od {where} GROUP BY 1),
        x AS (SELECT destination AS station, SUM(count) AS exits FROM od {where} GROUP BY 1)
        SELECT station, COALESCE(entries, 0) AS entries, COALESCE(exits, 0) AS exits,
               COALESCE(entries, 0) + COALESCE(exits, 0) AS total,
               COALESCE(entries, 0) / n.n_days AS entries_per_day,
               COALESCE(exits, 0) / n.n_days AS exits_per_day
        FROM e FULL JOIN x USING (station), n
        ORDER BY total DESC
    """, params * 3)


def top_od_pairs(n: int = 20, start=None, end=None, undirected: bool = True,
                 exclude_same: bool = True) -> pd.DataFrame:
    """人次最多的 OD 組合。

    undirected=True 時把 A→B 與 B→A 合併（「哪兩站之間最多人搭」），站名依字典序排成 station_a, station_b；
    回傳欄位：station_a, station_b, trips, trips_per_day（undirected=False 時為 origin, destination, ...）
    """
    extra = "origin <> destination" if exclude_same else None
    where, params = _where(start, end, extra)
    if undirected:
        a, b = "LEAST(origin, destination)", "GREATEST(origin, destination)"
        cols = ("station_a", "station_b")
    else:
        a, b = "origin", "destination"
        cols = ("origin", "destination")
    dwhere, dparams = _where(start, end)
    return query(f"""
        WITH n AS (SELECT COUNT(DISTINCT date) AS n_days FROM od {dwhere})
        SELECT {a} AS {cols[0]}, {b} AS {cols[1]}, SUM(count) AS trips, SUM(count) / ANY_VALUE(n.n_days) AS trips_per_day
        FROM od, n {where}
        GROUP BY 1, 2 ORDER BY trips DESC LIMIT {int(n)}
    """, dparams + params)


def weekday_hour_matrix(start=None, end=None) -> pd.DataFrame:
    """星期 × 時段的平均每小時人次（7 列 × 24 欄），列＝週一～週日，欄＝0～23 時。
    停駛時段（02～04）為 NaN。只看星期幾，不分是否為國定假日。
    """
    where, params = _where(start, end)
    df = query(f"""
        WITH per_day AS (
            SELECT date, weekday, hour, SUM(count) AS trips FROM od {where} GROUP BY ALL
        ),
        days AS (SELECT weekday, COUNT(DISTINCT date) AS n FROM per_day GROUP BY 1)
        SELECT p.weekday, p.hour, SUM(p.trips) / ANY_VALUE(d.n) AS avg_trips
        FROM per_day p JOIN days d USING (weekday) GROUP BY ALL
    """, params)
    m = df.pivot(index="weekday", columns="hour", values="avg_trips").reindex(index=range(1, 8), columns=range(24))
    m.index = [f"週{WEEKDAY_NAMES[i - 1]}" for i in m.index]
    return m


def am_pm_ratio(start=None, end=None, am=(7, 8), pm=(17, 18)) -> pd.DataFrame:
    """每站工作日「早上進站 ÷ 傍晚進站」比例，用來初步判斷住宅區或辦公區。

    預設 am=(7, 8) 代表 07:00～08:59、pm=(17, 18) 代表 17:00～18:59，只用工作日。
    比例 > 1：早上出門的人多 → 偏住宅區；比例 < 1：傍晚離開的人多 → 偏辦公／商業區。
    欄位：station, am_entries, pm_entries, ratio, log2_ratio（以每日平均計）
    """
    am_list = ", ".join(str(int(h)) for h in am)
    pm_list = ", ".join(str(int(h)) for h in pm)
    where, params = _where(start, end, "NOT od.is_holiday")
    df = query(f"""
        WITH n AS (SELECT COUNT(DISTINCT date) AS n_days FROM od {where})
        SELECT origin AS station,
               SUM(count) FILTER (hour IN ({am_list})) / ANY_VALUE(n.n_days) AS am_entries,
               SUM(count) FILTER (hour IN ({pm_list})) / ANY_VALUE(n.n_days) AS pm_entries
        FROM od, n {where}
        GROUP BY 1
    """, params * 2)
    df["ratio"] = df["am_entries"] / df["pm_entries"]
    # 取 log2 讓「2 倍」和「1/2 倍」對稱（+1 與 -1），畫圖時用發散色比較直覺
    df["log2_ratio"] = np.log2(df["ratio"].where(df["ratio"] > 0))
    return df.sort_values("ratio", ascending=False).reset_index(drop=True)
