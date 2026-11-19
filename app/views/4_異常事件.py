"""異常事件：哪些日子、哪些車站的人次明顯偏離平常？

資料來自 app/data/anomaly_events.csv 與 anomaly_curves.parquet（analysis/05_anomaly.py 產生），網站不重算。
基準＝同站、同方向、同星期、同時段「過去 8 週」正常日的中位數；|穩健 z| > 3 且偏離 ≥ 30 人為異常，
同一天、相鄰時段、附近車站的異常合併成一個事件。
"""
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

DATA = Path(__file__).absolute().parent.parent / "data"
WD = "一二三四五六日"
SH_TICKS = {6: "06", 9: "09", 12: "12", 15: "15", 18: "18", 21: "21", 24: "00", 25: "01"}


@st.cache_data
def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    ev = pd.read_csv(DATA / "anomaly_events.csv", parse_dates=["date"], keep_default_na=False,
                     dtype={"note": str, "plaza_events": str, "label": str})
    cv = pd.read_parquet(DATA / "anomaly_curves.parquet")
    return ev, cv


ev, cv = load()

st.title("🚨 異常事件")
st.caption("基準＝同站、同方向（進/出）、同星期、同時段「過去 8 週」正常日的中位數；"
           "穩健 z（以 MAD 計算）超過 3 且偏離 ≥ 30 人算異常，同一天、相鄰時段、附近車站的異常合併成一個事件。")

# ---------------------------------------------------------------- 篩選
st.sidebar.header("篩選")
scope = st.sidebar.radio("範圍", ["局部", "全系統", "全部"], help="全系統＝同一事件涉及 ≥ 40 站（颱風、疫情、跨年）")
sign = st.sidebar.radio("方向", ["全部", "增加", "減少"], horizontal=True)
years = sorted(ev["date"].dt.year.unique())
yr = st.sidebar.select_slider("年份", options=years, value=(years[0], years[-1]))
known = st.sidebar.checkbox("只看已知事件（颱風假、跨年）")
show_special = st.sidebar.checkbox("包含國定假日／補班日", value=False,
                                   help="這些日子的基準是用一般日算的，偏離本來就大（例如春節），預設不列")
kw = st.sidebar.text_input("車站關鍵字", placeholder="例如：市政府")

f = ev[(ev["date"].dt.year >= yr[0]) & (ev["date"].dt.year <= yr[1])]
if scope != "全部":
    f = f[f["scope"] == scope]
if sign != "全部":
    f = f[f["sign"] == sign]
if known:
    f = f[f["label"] != ""]
if not show_special:
    f = f[~f["special"]]
if kw:
    f = f[f["stations"].str.contains(kw, regex=False)]
f = f.sort_values("excess", key=abs, ascending=False).reset_index(drop=True)

# ---------------------------------------------------------------- 事件列表
st.subheader(f"事件列表（{len(f)} 件，依偏離人數排序）")
if f.empty:
    st.info("沒有符合條件的事件")
    st.stop()

tbl = pd.DataFrame({
    "日期": f["date"].dt.strftime("%Y-%m-%d") + "（" + f["wd"].map(lambda w: WD[w - 1]) + "）",
    "時段": f["hour_start"].map("{:02d}".format) + "～" + f["hour_end"].map("{:02d}".format),
    "方向": f["sign"], "範圍": f["scope"], "站數": f["n_stations"],
    "偏離人次": f["excess"].round(0), "偏離 %": f["pct"] * 100,
    "主要車站": f["stations"], "已知事件": f["label"], "附近廣場活動": f["plaza_events"],
})
sel = st.dataframe(
    tbl, hide_index=True, width="stretch", height=360, on_select="rerun", selection_mode="single-row",
    column_config={"偏離人次": st.column_config.NumberColumn(format="%+,.0f"),
                   "偏離 %": st.column_config.NumberColumn(format="%+.0f%%"),
                   "主要車站": st.column_config.TextColumn(width="large")},
)
rows = sel.selection.rows
i = rows[0] if rows else 0
if not rows:
    st.caption("👆 點選一列查看「實際 vs 預期」曲線（目前顯示第一列）")

# ---------------------------------------------------------------- 實際 vs 預期
e = f.iloc[i]
title = f"{e['date']:%Y-%m-%d}（{WD[e['wd'] - 1]}{'，' + e['note'] if e['note'] else ''}）"
st.subheader(f"實際 vs 預期：{title}")
c1, c2, c3 = st.columns(3)
c1.metric("偏離人次", f"{e['excess']:+,.0f}", f"{e['pct']:+.0%}", delta_color="normal")
c2.metric("涉及車站", f"{e['n_stations']} 站")
c3.metric("時段", f"{e['hour_start']:02d}～{e['hour_end']:02d} 時")
if e["label"]:
    st.info(f"已知事件：{e['label']}")
if e["plaza_events"]:
    st.caption(f"附近 1 km 內當天的捷運廣場活動：{e['plaza_events']}")

c = cv[cv["event_id"] == e["event_id"]]
opts = [s for s in c["station"].unique() if s != "全系統"] + ["全系統"]
station = st.radio("車站", opts, horizontal=True, help="事件中偏離最大的前 3 站，以及當天全系統合計")
d = c[c["station"] == station].sort_values("sh")

cols = st.columns(2)
for col, (direction, name) in zip(cols, [("entries", "進站"), ("exits", "出站")]):
    x = d[d["dir"] == direction]
    with col:
        if x.empty:
            st.info(f"{station} 沒有{name}資料（2023-05-23 後的環狀線站）")
            continue
        fig = go.Figure()
        fig.add_scatter(x=x["sh"], y=x["base"], name="預期（基準）", mode="lines",
                        line=dict(color="#8C8C8C", width=2, dash="dash"))
        fig.add_scatter(x=x["sh"], y=x["v"], name="實際", mode="lines+markers",
                        line=dict(color="#C44E52", width=2.5), marker=dict(size=5))
        lo, hi = e["sh_start"], e["sh_end"]
        fig.add_vrect(x0=lo - 0.5, x1=hi + 0.5, fillcolor="#C44E52", opacity=0.07, line_width=0)
        fig.update_layout(
            title=dict(text=f"{station} {name}", font=dict(size=15)), height=330,
            margin=dict(l=10, r=10, t=45, b=10), hovermode="x unified",
            xaxis=dict(title="時段（營運日；00、01 為隔天凌晨）", tickvals=list(SH_TICKS), ticktext=list(SH_TICKS.values()),
                       range=[5, 25.5]),
            yaxis=dict(title="人次", rangemode="tozero"),
            legend=dict(orientation="h", y=1.12, x=1, xanchor="right"),
        )
        st.plotly_chart(fig, width="stretch")

st.caption("淡紅底色＝事件涵蓋的時段。02～04 時停駛不分析；國定假日的基準不適用（用一般日比較），所以預設不列出。")
