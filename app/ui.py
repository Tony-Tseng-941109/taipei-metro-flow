"""網站共用：資料讀取（全部有快取）、配色、地圖底層、圖表樣式、頁尾。

規則：
- 每一頁只能透過這裡的 load_* 讀資料，而這裡只讀 app/data/（由 src/precompute.py 產生）。
- 配色固定意義：進站＝藍、出站＝橘、灰色虛線＝比較基準；車站分群 4 色在地圖與圖表一致。
  4 個群色已用程式驗證，色盲也能兩兩分辨。
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

DATA = Path(__file__).absolute().parent / "data"

# ---------------------------------------------------------------- 配色
ENTRY, EXIT, BASE = "#257de0", "#f47230", "#7a7a7a"
DIRECTIONS = {"進站": ("entries", ENTRY), "出站": ("exits", EXIT)}
CLUSTER_COLORS = ["#257de0", "#f2a600", "#00b894", "#c0392b"]
CLUSTER_DESC = {
    "住宅型": "早上進站多、傍晚出站多：居民從這裡出門上班上學、晚上回家",
    "混合／轉乘型": "早晚都有進有出、兩個尖峰都不高：住商混合、轉乘大站、觀光與商圈",
    "辦公型": "早上出站、傍晚進站的尖峰都很明顯，晚上人少：純商辦區",
    "市中心商辦型": "形狀像辦公型但較緩，晚上 20～23 時仍有不少人：市中心的辦公＋商圈",
}
WEEKDAYS = "一二三四五六日"
RING_NOTE = ("2023-05-23 起環狀線營運權移轉新北捷運，北捷資料不再包含「在純環狀線車站出站」的旅次："
             "這些站沒有出站人次，環狀線沿線各站的進站人次也因此少算（純環狀線站約少一半）。")
SOURCE = """
**資料來源**
- 人流：臺北大眾捷運股份有限公司 2017～2026 年「[臺北捷運各站分時進出量統計](https://data.gov.tw/dataset/128506)」（每日分時各站 OD 流量統計資料）
- 車站位置：臺北大眾捷運股份有限公司 2026 年「[臺北捷運車站出入口座標](https://data.gov.tw/dataset/128428)」，取各站出入口的中位數
- 工作日與放假日：行政院人事行政總處 2017～2027 年「[中華民國政府行政機關辦公日曆表](https://data.gov.tw/dataset/14718)」

此開放資料依政府資料開放授權條款 (Open Government Data License) 進行公眾釋出，使用者於遵守本條款各項規定之前提下，得利用之。
政府資料開放授權條款：https://data.gov.tw/license

本網站為學生作業，資料經清理與聚合，與上述機關無關。
"""


def rgb(h: str) -> list[int]:
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


# ---------------------------------------------------------------- 讀檔
@st.cache_data
def load_summary() -> dict:
    return json.loads((DATA / "summary.json").read_text(encoding="utf-8"))


@st.cache_data
def load_stations() -> pd.DataFrame:
    return pd.read_csv(DATA / "stations.csv")


@st.cache_data
def load_lines() -> list[dict]:
    lines = json.loads((DATA / "lines.json").read_text(encoding="utf-8"))
    for ln in lines:
        ln["rgb"] = rgb(ln["color"])
    return lines


@st.cache_data
def load_avg() -> pd.DataFrame:
    df = pd.read_parquet(DATA / "station_hour_avg.parquet")
    df["station"] = df["station"].astype(str)
    return df


@st.cache_data
def load_system_daily() -> pd.DataFrame:
    return pd.read_parquet(DATA / "system_daily.parquet")


@st.cache_data(max_entries=30)
def load_day(day: dt.date) -> pd.DataFrame:
    """某一天的每站每小時人次。只讀需要的區塊，不把 860 萬列全部載進記憶體。"""
    df = pd.read_parquet(DATA / "station_hour_daily.parquet", filters=[("date", "==", day)],
                         columns=["hour", "station", "entries", "exits"])
    df["station"] = df["station"].astype(str)
    return df


@st.cache_data
def load_csv(name: str, **kw) -> pd.DataFrame:
    return pd.read_csv(DATA / name, **kw)


@st.cache_data
def load_parquet(name: str) -> pd.DataFrame:
    return pd.read_parquet(DATA / name)


# ---------------------------------------------------------------- 營運時段
# 資料的日期是營運日：00、01 時其實是隔天凌晨 → 圖表橫軸排成 05…23、00、01
HOUR_AXIS = dict(title="時段（時；00、01 為隔天凌晨）", tickvals=[6, 9, 12, 15, 18, 21, 24],
                 ticktext=["06", "09", "12", "15", "18", "21", "00"], range=[4.8, 25.2])


def service_hours(df: pd.DataFrame) -> pd.DataFrame:
    """加上 sh（營運時段 5～25）與 clock（顯示用），去掉停駛的 02～04 時，並排序。"""
    df = df[~df["hour"].isin([2, 3, 4])].copy()
    df["sh"] = df["hour"].astype(int).where(df["hour"] >= 5, df["hour"].astype(int) + 24)
    df["clock"] = df["hour"].map("{:02d} 時".format)
    return df.sort_values("sh")


# ---------------------------------------------------------------- 圖表與地圖
def style(fig, title: str, height: int = 360, **layout):
    """統一圖表樣式：標題在左上、圖例在標題下方、淡格線。"""
    fig.update_layout(
        title=dict(text=title, font=dict(size=15), x=0, xanchor="left", y=0.98, yanchor="top"), height=height,
        margin=dict(l=10, r=10, t=74, b=10), hovermode="x unified",
        legend=dict(orientation="h", x=0, xanchor="left", y=1.02, yanchor="bottom"),
        plot_bgcolor="white", paper_bgcolor="white",
    )
    fig.update_xaxes(gridcolor="#ececec", zeroline=False)
    fig.update_yaxes(gridcolor="#ececec", zerolinecolor="#cfcfcf")
    fig.update_layout(**layout)
    return fig


def station_map(points: pd.DataFrame, tooltip: str, height: int = 600, zoom: float = 10.6) -> None:
    """路線＋車站圓點地圖。points 需有 lon, lat, radius, color（RGBA）與 tooltip 用到的欄位。"""
    deck = pdk.Deck(
        layers=[
            pdk.Layer("PathLayer", load_lines(), get_path="path", get_color="rgb", width_min_pixels=2,
                      get_width=30, opacity=0.3, pickable=False),
            pdk.Layer("ScatterplotLayer", points, get_position=["lon", "lat"], get_radius="radius",
                      get_fill_color="color", get_line_color=[70, 70, 70, 140], line_width_min_pixels=0.5,
                      stroked=True, pickable=True, auto_highlight=True),
        ],
        initial_view_state=pdk.ViewState(latitude=25.05, longitude=121.53, zoom=zoom, pitch=0),
        map_provider="carto", map_style="light",
        tooltip={"html": tooltip, "style": {"fontSize": "13px"}},
    )
    st.pydeck_chart(deck, height=height)


def show(fig) -> None:
    """顯示圖表。關掉工具列（手機上會蓋住標題）與拖曳縮放（手機上會卡住頁面捲動）。"""
    fig.update_layout(dragmode=False)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


MOBILE_CSS = """
<style>
.mobile-hint {display: none;}
@media (max-width: 640px) {
  h1 {font-size: 1.75rem !important;}
  .mobile-hint {display: block; font-size: 0.85rem; background: #eef5fd; border-radius: 6px; padding: 6px 10px;}
}
</style>
"""


def header(icon: str, title: str, intro: str, filters: bool = True) -> None:
    """頁面標題。手機上側邊欄預設收起，多顯示一行提示。"""
    what = "選單與篩選條件" if filters else "選單"
    st.title(f"{icon} {title}")
    st.caption(intro)
    st.html(MOBILE_CSS + f"<div class='mobile-hint'>點左上角 » 可以打開{what}</div>")


def footer(method: str, extra_source: str = "") -> None:
    """每頁最下方的「資料來源與方法說明」折疊區塊。"""
    st.divider()
    with st.expander("資料來源與方法說明"):
        head, tail = SOURCE.strip().split("\n\n", 1)      # 各頁額外來源接在清單後面、授權聲明前面
        st.markdown(f"**方法**\n{method.strip()}\n\n{head}\n{extra_source.strip()}\n\n{tail}")
