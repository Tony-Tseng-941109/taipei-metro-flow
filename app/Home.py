"""網站入口與首頁：streamlit run app/Home.py

為什麼不用 app/pages/ 自動分頁：Streamlit 掃描 pages/ 時會把路徑展開成 \\\\BeeStation\\... 這種網路路徑，
新版基於安全考量會直接拒絕（專案放在 NAS 的 Z: 上就會出錯）。
改用 st.navigation 以「相對路徑」註冊 app/views/ 裡的頁面，在本機或 NAS 上都能跑。
新增頁面時，在下方 PAGES 加一行即可。
"""
from pathlib import Path

import pandas as pd
import streamlit as st

DATA = Path(__file__).absolute().parent / "data"

st.set_page_config(page_title="台北捷運人流大數據", page_icon="🚇", layout="wide")


@st.cache_data
def load_daily() -> pd.DataFrame:
    return pd.read_parquet(DATA / "station_hour_daily.parquet", columns=["date", "entries"])


def home() -> None:
    st.title("🚇 台北捷運人流大數據分析")
    st.write("「大數據與程式設計導論」期末專案：用北捷每日分時各站 OD 流量，看台北人一天怎麼移動。")

    daily = load_daily()
    per_day = daily.groupby("date")["entries"].sum()
    c1, c2, c3 = st.columns(3)
    c1.metric("資料期間", f"{per_day.index.min()} ～ {per_day.index.max()}")
    c2.metric("總人次", f"{per_day.sum() / 1e8:.2f} 億")
    c3.metric("平均每日人次", f"{per_day.mean() / 1e4:.0f} 萬")

    st.subheader("頁面")
    st.markdown("""
- **熱力地圖**：各站每小時進站／出站／淨流入的動態地圖，可播放一天的變化
- **車站分群**：依工作日 24 小時人流曲線的形狀，用 K-means 把車站分成住宅型、辦公型等 4 群
- **異常事件**：和「過去 8 週同星期同時段」相比人次明顯偏離的事件（颱風假、跨年、燈節、煙火…），可看實際 vs 預期曲線
- **天氣影響**：控制同站同星期同時段後，下雨時各站人流的變化；單站雨天 vs 無雨曲線與敏感度地圖
""")

    st.subheader("資料說明")
    st.markdown("""
- 來源：政府資料開放平台「[臺北捷運每日分時各站OD流量統計](https://data.gov.tw/dataset/128506)」
- 時段 08 代表 08:00～08:59；02～04 時停駛
- 工作日＝政府辦公日（含週六補班），放假日＝週末、國定假日與補假
- 轉乘站合併為一站（例如板橋、大坪林）
- 2023-05-23 起環狀線營運權移轉新北捷運，北捷資料不含環狀線車站的出站人次
""")


PAGES = [
    st.Page(home, title="首頁", icon="🏠", default=True),
    st.Page("views/1_熱力地圖.py", title="熱力地圖", icon="🗺️"),
    st.Page("views/2_車站分群.py", title="車站分群", icon="🧩"),
    st.Page("views/4_異常事件.py", title="異常事件", icon="🚨"),
    st.Page("views/7_天氣影響.py", title="天氣影響", icon="🌧️"),
]
st.navigation(PAGES).run()
