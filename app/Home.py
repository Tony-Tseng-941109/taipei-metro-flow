"""網站入口與首頁：streamlit run app/Home.py

頁面用 st.navigation 以相對路徑註冊 app/views/ 裡的檔案，不用 app/pages/ 自動分頁：
Streamlit 掃描 pages/ 時會把網路磁碟路徑展開，新版基於安全考量會拒絕。
新增頁面時，在下方 PAGES 加一行即可。
"""
import streamlit as st

import ui

st.set_page_config(page_title="台北捷運人流大數據", page_icon="🚇", layout="wide")


def home() -> None:
    ui.header("🚇", "台北捷運人流大數據分析",
              "「大數據與程式設計導論」期末專案：從近十年、每小時、站到站的搭乘紀錄，看台北人怎麼移動。", filters=False)
    s = ui.load_summary()
    c1, c2, c3, c4 = st.columns([1, 1.4, 1, 1.1])
    c1.metric("資料筆數", f"{s['od_rows'] / 1e8:.2f} 億筆", help="每一筆＝某天某小時，從 A 站進、B 站出的人次")
    c2.metric("時間範圍", "～".join(f"{d[:4]}/{int(d[5:7])}" for d in (s["date_min"], s["date_max"])),
              help=f"{s['date_min']} ～ {s['date_max']}，共 {s['n_days']:,} 天")
    c3.metric("最繁忙車站", s["busiest_station"], help=f"全期間平均每日進站＋出站 {s['busiest_per_day'] / 1e4:.1f} 萬人次")
    c4.metric("平均每日運量", f"{s['avg_daily_trips'] / 1e4:.0f} 萬人次", help=f"總人次 {s['total_trips'] / 1e8:.2f} 億")

    st.subheader("從哪裡開始看")
    for page, text in INTRO:
        left, right = st.columns([1, 4], vertical_alignment="center")
        left.page_link(page)
        right.write(text)

    ui.footer(f"""
- 原始 CSV 約 33 GB，轉成 Parquet 後 622 MB，用 DuckDB 查詢；網站只讀預先聚合好的小檔
- 時段 08 代表 08:00～08:59；02～04 時停駛。日期是「營運日」，00、01 時屬於前一個營運日
- 工作日＝政府辦公日（含週六補班），放假日＝週末、國定假日與補假
- 轉乘站合併為一站（例如板橋、大坪林），共 {s['n_stations']} 站
- {ui.RING_NOTE}
""")


HEAT = st.Page("views/1_熱力地圖.py", title="熱力地圖", icon="🗺️")
STATION = st.Page("views/6_車站查詢.py", title="車站查詢", icon="🔎")
CLUSTER = st.Page("views/2_車站分群.py", title="車站分群", icon="🧩")
ANOMALY = st.Page("views/4_異常事件.py", title="異常事件", icon="🚨")
COVID = st.Page("views/5_疫情前後.py", title="疫情前後", icon="😷")
WEATHER = st.Page("views/7_天氣影響.py", title="天氣影響", icon="🌧️")
INTRO = [
    (HEAT, "播放一天 24 小時，看早上人潮湧向市中心、晚上流回郊區。"),
    (STATION, "選一個車站，看 24 小時人流、最常去的 10 個目的地和歷年運量。"),
    (CLUSTER, "用 K-means 依人流曲線的形狀，把車站分成住宅型、辦公型等 4 群。"),
    (ANOMALY, "找出人次明顯偏離平常的日子：颱風假、跨年夜、疫情警戒。"),
    (COVID, "和 2019 年相比，哪些站的人回來了、哪些站沒有？三級警戒時誰掉最多？"),
    (WEATHER, "下雨時哪些站人變少、哪些站反而變多？"),
]
st.navigation([st.Page(home, title="首頁", icon="🏠", default=True), *(p for p, _ in INTRO)]).run()
