"""動態熱力地圖：各站每小時的進站／出站／淨流入。

資料全部來自 app/data/ 的預先聚合檔（src/precompute.py 產生），不查 OD 明細。
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pydeck as pdk
import streamlit as st

DATA = Path(__file__).absolute().parent.parent / "data"
NO_SERVICE = {2, 3, 4}          # 停駛時段
PLAY_INTERVAL = 0.8             # 播放時每幾秒前進一小時
MAX_RADIUS = 650                # 最大圓點半徑（公尺）
VIEW = pdk.ViewState(latitude=25.05, longitude=121.53, zoom=11, pitch=0)


# ---------------------------------------------------------------- 讀檔（快取）
@st.cache_data
def load_avg() -> pd.DataFrame:
    return pd.read_parquet(DATA / "station_hour_avg.parquet")


@st.cache_data
def load_daily() -> pd.DataFrame:
    df = pd.read_parquet(DATA / "station_hour_daily.parquet")
    df["station"] = df["station"].astype(str)
    return df


@st.cache_data
def load_stations() -> pd.DataFrame:
    return pd.read_csv(DATA / "stations.csv")


@st.cache_data
def load_lines() -> list[dict]:
    lines = json.loads((DATA / "lines.json").read_text(encoding="utf-8"))
    for ln in lines:
        h = ln["color"].lstrip("#")
        ln["rgb"] = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    return lines


avg_all, daily_all, stations = load_avg(), load_daily(), load_stations()

# ---------------------------------------------------------------- 側欄：選資料
st.sidebar.header("設定")
source = st.sidebar.radio("資料", ["工作日平均", "放假日平均", "指定日期"],
                          help="工作日＝政府辦公日（含週六補班）；放假日＝週末、國定假日與補假")
metric = st.sidebar.radio("指標", ["進站", "出站", "淨流入"],
                          help="淨流入＝出站 − 進站：正（紅）代表人潮湧入、負（藍）代表人潮離開")

if source == "指定日期":
    dates = sorted(daily_all["date"].unique())
    # 預設選最後一個「完整」的日子（2026-01-01 只有跨年凌晨幾小時）
    n_hours = daily_all.groupby("date")["hour"].nunique()
    default = n_hours[n_hours >= 19].index.max()
    day = st.sidebar.date_input("日期", value=default, min_value=dates[0], max_value=dates[-1])
    sel = daily_all[daily_all["date"] == day][["hour", "station", "entries", "exits"]]
    title = f"{day}"
    if sel.empty:
        st.warning(f"{day} 沒有資料")
    elif sel["hour"].nunique() < 19:
        st.warning(f"{day} 只有 {sel['hour'].nunique()} 個時段的資料（可能不完整，例如跨年凌晨被放在別的月份檔）")
else:
    day_type = source[:3]
    # 天數太少（例如 2026 只有元旦凌晨）的年份平均沒有代表性，不列入選項
    n = avg_all.groupby(["year", "day_type"])["n_days"].first().unstack()
    years = sorted(n.index[n.sum(axis=1) >= 30], reverse=True)
    year = st.sidebar.selectbox("年份", years)
    sel = avg_all[(avg_all["year"] == year) & (avg_all["day_type"] == day_type)]
    n_days = int(sel["n_days"].iloc[0]) if len(sel) else 0
    sel = sel[["hour", "station", "entries", "exits"]]
    title = f"{year} 年{day_type}平均（{n_days} 天）"

sel = sel.assign(net=sel["exits"] - sel["entries"])
value_col = {"進站": "entries", "出站": "exits", "淨流入": "net"}[metric]

# 沒有出站資料的站（2023-05-23 後的環狀線）：出站與淨流入無意義，改畫灰點
no_exit = set(sel.groupby("station")["exits"].sum().loc[lambda s: s == 0].index)

# 色階上限固定為「全天的最大值」，播放時不同時段的顏色才能互相比較
valid = sel[~sel["station"].isin(no_exit)] if metric != "進站" else sel
vmax = float(valid[value_col].abs().max()) if len(valid) else 1.0
vmax = vmax or 1.0


# ---------------------------------------------------------------- 顏色與大小
def seq_color(t: np.ndarray) -> np.ndarray:
    """0→1 對應淺黃→橘→深紅（單色漸層）。"""
    stops = np.array([[255, 237, 160], [254, 178, 76], [240, 59, 32], [128, 0, 38]], dtype=float)
    x = np.clip(t, 0, 1) * (len(stops) - 1)
    i = np.minimum(x.astype(int), len(stops) - 2)
    f = (x - i)[:, None]
    return stops[i] * (1 - f) + stops[i + 1] * f


def div_color(t: np.ndarray) -> np.ndarray:
    """-1→1 對應藍（離開）→淺灰→紅（湧入）。"""
    blue, mid, red = np.array([33, 102, 172.]), np.array([230, 230, 230.]), np.array([178, 24, 43.])
    t = np.clip(t, -1, 1)[:, None]
    a = np.abs(t) ** 0.6  # 稍微拉高小數值的飽和度，避免大部分站都是灰色
    return np.where(t >= 0, mid * (1 - a) + red * a, mid * (1 - a) + blue * a)


def build_points(hour: int) -> pd.DataFrame:
    df = stations.merge(sel[sel["hour"] == hour], left_on="station_name", right_on="station", how="left")
    df[["entries", "exits", "net"]] = df[["entries", "exits", "net"]].fillna(0)
    v = df[value_col].to_numpy(dtype=float)
    missing = df["station_name"].isin(no_exit) & (metric != "進站")
    t = v / vmax
    rgb = div_color(t) if metric == "淨流入" else seq_color(t)
    rgb[missing.to_numpy()] = [160, 160, 160]
    df["color"] = [[int(r), int(g), int(b), 210] for r, g, b in rgb]
    # 半徑 ∝ √人次 → 圓面積與人次成正比；最小 60 公尺讓沒人的站也看得到
    r = MAX_RADIUS * np.sqrt(np.abs(t))
    df["radius"] = np.where(missing, 80, np.maximum(r, 60))
    fmt = lambda x: f"{x:,.0f}"  # noqa: E731
    df["info"] = [
        ("進站 " + fmt(e) + "<br/>（無出站資料：環狀線）") if m else
        (f"進站 {fmt(e)}<br/>出站 {fmt(x)}<br/>淨流入 {n:+,.0f}" if metric == "淨流入"
         else f"{metric} {fmt(e if metric == '進站' else x)} 人次")
        for e, x, n, m in zip(df["entries"], df["exits"], df["net"], missing)
    ]
    df["lines"] = df["lines"].str.replace("|", "、", regex=False)
    return df


def make_deck(points: pd.DataFrame) -> pdk.Deck:
    line_layer = pdk.Layer(
        "PathLayer", load_lines(), get_path="path", get_color="rgb", width_min_pixels=2,
        get_width=30, opacity=0.35, pickable=False,
    )
    dot_layer = pdk.Layer(
        "ScatterplotLayer", points, get_position=["lon", "lat"], get_radius="radius",
        get_fill_color="color", get_line_color=[80, 80, 80, 120], line_width_min_pixels=0.5,
        stroked=True, pickable=True, auto_highlight=True,
    )
    return pdk.Deck(
        layers=[line_layer, dot_layer], initial_view_state=VIEW,
        map_provider="carto", map_style="light",
        tooltip={"html": "<b>{station_name}</b>（{lines}）<br/>{info}",
                 "style": {"fontSize": "13px"}},
    )


# ---------------------------------------------------------------- 播放控制
st.title("🗺️ 動態熱力地圖")
st.caption(f"{title}｜{metric}｜圓點面積與顏色代表人次"
           + ("；紅＝湧入（出站多於進站）、藍＝離開" if metric == "淨流入" else "")
           + f"｜色階上限 {vmax:,.0f}")

if "hour" not in st.session_state:
    st.session_state.hour = 8
if "playing" not in st.session_state:
    st.session_state.playing = False


def toggle_play():
    if not st.session_state.playing and st.session_state.hour >= 23:
        st.session_state.hour = 0  # 已在最後一小時，按播放就從頭開始
    st.session_state.playing = not st.session_state.playing


st.button("⏸ 暫停" if st.session_state.playing else "▶ 播放（跑完一天）", on_click=toggle_play)


# 只有播放中才定時重跑；fragment 只重畫滑桿與地圖，不重跑整頁
@st.fragment(run_every=PLAY_INTERVAL if st.session_state.playing else None)
def map_view():
    if st.session_state.playing:
        if st.session_state.hour >= 23:
            st.session_state.playing = False
            st.rerun(scope="app")  # 停止計時，並把按鈕換回「播放」
        st.session_state.hour += 1
    hour = st.slider("時段（時）", 0, 23, key="hour", format="%d 時")
    if hour in NO_SERVICE:
        st.info(f"{hour:02d}:00～{hour:02d}:59 捷運停駛")
    points = build_points(hour)
    st.pydeck_chart(make_deck(points), height=640)

    if hour not in NO_SERVICE:
        st.markdown(f"**{hour:02d}:00～{hour:02d}:59 前 10 名**")
        show = points[~(points["station_name"].isin(no_exit) & (metric != "進站"))]
        top = show.sort_values(value_col, ascending=False, key=abs if metric == "淨流入" else None).head(10)
        st.dataframe(
            top[["station_name", "lines", "entries", "exits", "net"]].rename(columns={
                "station_name": "車站", "lines": "路線", "entries": "進站", "exits": "出站", "net": "淨流入"}),
            hide_index=True, width="stretch",
            column_config={c: st.column_config.NumberColumn(format="%.0f") for c in ["進站", "出站", "淨流入"]},
        )


map_view()

if no_exit and metric != "進站":
    st.caption("灰點：2023-05-23 起環狀線營運權移轉新北捷運，北捷資料不含這些站的出站人次。")
