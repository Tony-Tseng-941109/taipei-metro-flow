"""車站查詢：選一站，看 24 小時曲線、所屬群別、最常去的 10 個目的地、歷年運量。"""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui

avg, dest = ui.load_avg(), ui.load_parquet("station_top_dest.parquet")
stations = ui.load_stations().set_index("station_name")
clusters = ui.load_csv("station_clusters.csv").set_index("station_name")
line_names = {ln["code"]: ln["name"] for ln in ui.load_lines()}
LAST = ui.load_summary()["date_max"]

# ---------------------------------------------------------------- 側欄
st.sidebar.header("篩選")
names = sorted(avg["station"].unique())
station = st.sidebar.selectbox("車站", names, index=names.index("台北車站"), help="可以直接輸入站名搜尋")
mine = avg[avg["station"] == station]
years = sorted(mine["year"].unique(), reverse=True)
year = st.sidebar.selectbox("年份", years, format_func=lambda y: f"{y}（至 {int(LAST[5:7])} 月）" if str(y) == LAST[:4] else str(y))
day_type = st.sidebar.radio("日子", ["工作日", "放假日"], help="工作日＝政府辦公日（含週六補班）；放假日＝週末、國定假日與補假")

ui.header("🔎", f"車站查詢：{station}", "、".join(line_names[c] for c in stations.loc[station, "lines"].split("|")))

cur = mine[(mine["year"] == year) & (mine["day_type"] == day_type)]
if cur.empty:
    st.info(f"{station} 在 {year} 年沒有{day_type}的資料")
    st.stop()

# ---------------------------------------------------------------- 關鍵數字
same = avg[(avg["year"] == year) & (avg["day_type"] == day_type)].groupby("station")["entries"].sum()
rank = int(same.rank(ascending=False, method="min")[station])
has_exit = cur["exits"].sum() > 0
n_days = int(cur["n_days"].iloc[0])
c1, c2, c3, c4 = st.columns(4)
c1.metric("平均每日進站", f"{cur['entries'].sum():,.0f} 人次")
c2.metric("平均每日出站", f"{cur['exits'].sum():,.0f} 人次" if has_exit else "無資料")
c3.metric("進站排名", f"第 {rank} 名", help=f"{year} 年{day_type}，共 {len(same)} 站")
c4.metric("所屬群別", clusters["cluster_name"].get(station, "未分群"), help="依 2025 年工作日人流曲線的形狀分群，見「車站分群」頁")
if station in clusters.index:
    note = "（沒有出站資料，只依進站曲線判斷，可信度較低）" if clusters.loc[station, "assigned_by"] == "entries_only" else ""
    st.caption(f"{clusters.loc[station, 'cluster_name']}：{ui.CLUSTER_DESC[clusters.loc[station, 'cluster_name']]}{note}")
else:
    st.caption("這一站 2025 年還沒通車，所以沒有分群結果。")
if n_days < 30:
    st.warning(f"{station} 在 {year} 年只有 {n_days} 個{day_type}的資料，平均值僅供參考。")

# ---------------------------------------------------------------- 24 小時曲線、目的地
left, right = st.columns([1.35, 1])
with left:
    h = ui.service_hours(cur)
    fig = go.Figure()
    for name, (col, color) in ui.DIRECTIONS.items():
        if name == "出站" and not has_exit:
            continue
        fig.add_scatter(x=h["sh"], y=h[col], name=name, mode="lines", line=dict(color=color, width=2.5),
                        hovertemplate="%{y:,.0f} 人次")
    ui.style(fig, f"{year} 年{day_type}平均每小時人次", height=430, xaxis=ui.HOUR_AXIS, yaxis=dict(title="人次", rangemode="tozero"))
    st.plotly_chart(fig, width="stretch")
with right:
    d = dest[(dest["year"] == year) & (dest["day_type"] == day_type) & (dest["station"] == station)].sort_values("rank")
    fig = go.Figure(go.Bar(
        x=d["trips_per_day"], y=d["dest"], orientation="h", marker_color=ui.ENTRY,
        text=d["trips_per_day"].map("{:,.0f}".format), textposition="outside", cliponaxis=False,
        customdata=d["share"] * 100, hovertemplate="%{y}：每日 %{x:,.0f} 人次，佔 %{customdata:.1f}%<extra></extra>"))
    ui.style(fig, f"從{station}出發，最常去的 10 站", height=430, hovermode="closest",
             xaxis=dict(title="平均每日人次", range=[0, float(d["trips_per_day"].max()) * 1.18]), yaxis=dict(autorange="reversed"))
    st.plotly_chart(fig, width="stretch")
st.caption(f"這 10 站合計佔{station}出發旅客的 {d['share'].sum():.0%}。"
           + (" 2023-05-23 起目的地不含純環狀線車站。" if year >= 2023 else ""))

# ---------------------------------------------------------------- 歷年運量
yr = mine.groupby(["year", "day_type"]).agg(entries=("entries", "sum"), exits=("exits", "sum"), n=("n_days", "first")).reset_index()
for c in ("entries", "exits"):
    yr[c] *= yr["n"]
yr = yr.groupby("year")[["entries", "exits", "n"]].sum()
yr["avg"] = yr["entries"] / yr["n"]          # 全年（工作日＋放假日）依天數加權的平均每日進站
labels = [f"{y}<br>（至 {int(LAST[5:7])} 月）" if str(y) == LAST[:4] else str(y) for y in yr.index]
fig = go.Figure(go.Bar(x=labels, y=yr["avg"], marker_color=ui.ENTRY, text=yr["avg"].map("{:,.0f}".format), textposition="outside",
                       cliponaxis=False, customdata=yr["n"], hovertemplate="平均每日進站 %{y:,.0f} 人次<br>有營運 %{customdata} 天<extra></extra>"))
ui.style(fig, "歷年運量：平均每日進站（全年）", height=360, hovermode="closest", xaxis=dict(type="category"),
         yaxis=dict(title="人次", range=[0, float(yr["avg"].max()) * 1.15]), bargap=0.35)
st.plotly_chart(fig, width="stretch")
if "Y" in stations.loc[station, "lines"].split("|"):
    st.warning("環狀線車站請不要直接比較 2023 年前後：2023-05-23 起，搭到純環狀線車站的旅次不再列入北捷資料，"
               "所以進站數字會突然變低（純環狀線站約少一半），不代表搭的人變少。")
if yr.index.min() <= 2020:
    st.caption("2020～2022 年受疫情影響，運量明顯較低。")

ui.footer(f"""
- 平均每日＝總人次 ÷ 該站當年**實際有營運的天數**。年中才通車或曾停駛的站，不會被沒開的日子拉低
- 目的地不含「同一站進出」；分群只用 2025 年工作日資料，不隨年份改變
- {ui.RING_NOTE}
""")
