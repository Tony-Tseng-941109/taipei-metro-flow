"""天氣影響：下雨時各站人流怎麼變？

資料來自 app/data/weather_*.csv（analysis/07_weather.py 產生），網站不重算。
比較方式：「實際 ÷ 正常值」—— 正常值＝同站、同方向、同星期、同時段，前後 4 週內同類日子且前 3 小時無雨的中位數。
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

DATA = Path(__file__).absolute().parent.parent / "data"
VIEW = pdk.ViewState(latitude=25.05, longitude=121.52, zoom=10.6, pitch=0)
SH_TICKS = {6: "06", 9: "09", 12: "12", 15: "15", 18: "18", 21: "21", 24: "00", 25: "01"}


@st.cache_data
def load():
    cur = pd.read_csv(DATA / "weather_station_curves.csv")
    sens = pd.read_csv(DATA / "weather_sensitivity.csv")
    slot = pd.read_csv(DATA / "weather_timeslot.csv")
    stn = pd.read_csv(DATA / "stations.csv")
    lines = json.loads((DATA / "lines.json").read_text(encoding="utf-8"))
    for ln in lines:
        h = ln["color"].lstrip("#")
        ln["rgb"] = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    return cur, sens, slot, stn, lines


cur, sens, slot, stn, lines = load()

st.title("🌧️ 天氣影響")
st.caption("比較「同一站、同星期、同時段」下雨與不下雨的差別（實際 ÷ 正常值），季節、星期、假日都已控制。"
           "天氣：中央氣象署 CODiS 逐時觀測，每站對應最近的測站；期間 2017～2019、2023～2026（排除疫情與颱風假）。")

tab1, tab2 = st.tabs(["單站：雨天 vs 無雨", "各站敏感度地圖"])

# ---------------------------------------------------------------- 單站曲線
with tab1:
    names = sorted(cur["station"].unique())
    c1, c2, c3 = st.columns([2, 1, 1])
    station = c1.selectbox("車站", names, index=names.index("淡水") if "淡水" in names else 0)
    day_type = c2.radio("日子", ["工作日", "放假日"], horizontal=True)
    direction = c3.radio("方向", ["進站", "出站"], horizontal=True)
    d = cur[(cur["station"] == station) & (cur["day_type"] == day_type)
            & (cur["dir"] == ("entries" if direction == "進站" else "exits"))].sort_values("sh")
    if d.empty:
        st.info("這一站沒有這個方向的資料（2023-05-23 後的環狀線站沒有出站）")
    else:
        dry = d["base_mean"] * d["ratio_dry"]
        rain = d["base_mean"] * d["ratio_rain"]
        fig = go.Figure()
        fig.add_scatter(x=d["sh"], y=dry, name="無雨", mode="lines", line=dict(color="#DD8452", width=2.5))
        fig.add_scatter(x=d["sh"], y=rain, name="下雨（≥ 0.5 mm/h）", mode="lines+markers",
                        line=dict(color="#4C72B0", width=2.5), marker=dict(size=5),
                        customdata=np.c_[(d["ratio_rain"] / d["ratio_dry"] - 1) * 100, d["n_rain"]],
                        hovertemplate="%{y:,.0f} 人（%{customdata[0]:+.1f}%，%{customdata[1]:.0f} 個雨天時段）<extra>下雨</extra>")
        fig.update_layout(
            title=f"{station} {day_type} {direction}：平均每小時人次", height=420, hovermode="x unified",
            xaxis=dict(title="時段（營運日；00、01 為隔天凌晨）", tickvals=list(SH_TICKS), ticktext=list(SH_TICKS.values())),
            yaxis=dict(title="人次", rangemode="tozero"), legend=dict(orientation="h", y=1.1, x=1, xanchor="right"),
            margin=dict(l=10, r=10, t=60, b=10),
        )
        st.plotly_chart(fig, width="stretch")
        s = sens.set_index("station_name")
        if station in s.index:
            r = s.loc[station]
            m1, m2, m3 = st.columns(3)
            m1.metric("下雨時進站（06～23 時）", f"{r['eff']:+.1%}")
            m2.metric("工作日／放假日", f"{r['eff_workday']:+.1%} ／ {r['eff_holiday']:+.1%}")
            m3.metric("工作日早尖峰 07～08 時", f"{r['eff_am_peak']:+.1%}")
        st.caption("兩條線＝該時段的平均正常值 × 無雨（或下雨）時的「實際 ÷ 正常值」。雨天時段少的地方（例如深夜）比較不穩。")

# ---------------------------------------------------------------- 敏感度地圖
with tab2:
    metric = st.radio("指標", ["全部（06～23 時）", "工作日", "放假日", "工作日早尖峰"], horizontal=True)
    col = {"全部（06～23 時）": "eff", "工作日": "eff_workday", "放假日": "eff_holiday", "工作日早尖峰": "eff_am_peak"}[metric]
    m = stn.merge(sens, on="station_name", how="left")
    v = m[col].to_numpy()
    lim = np.nanmax(np.abs(v)) or 1
    t = np.clip(v / lim, -1, 1)
    red, mid, blue = np.array([178, 24, 43.]), np.array([240, 240, 240.]), np.array([33, 102, 172.])
    a = np.abs(np.nan_to_num(t))[:, None]
    rgb = np.where(np.nan_to_num(t)[:, None] < 0, mid * (1 - a) + red * a, mid * (1 - a) + blue * a)
    rgb[np.isnan(v)] = [170, 170, 170]
    m["color"] = [[int(r), int(g), int(b), 230] for r, g, b in rgb]
    m["radius"] = np.where(np.isnan(v), 70, 120 + 380 * np.abs(np.nan_to_num(t)))
    m["info"] = [f"{x:+.1%}" if not np.isnan(x) else "資料不足" for x in v]
    m["cl"] = m["cluster_name"].fillna("")
    m["lines"] = m["lines"].str.replace("|", "、", regex=False)
    deck = pdk.Deck(
        layers=[pdk.Layer("PathLayer", lines, get_path="path", get_color="rgb", width_min_pixels=2, get_width=30, opacity=.3),
                pdk.Layer("ScatterplotLayer", m, get_position=["lon", "lat"], get_radius="radius", get_fill_color="color",
                          get_line_color=[60, 60, 60, 150], line_width_min_pixels=.5, stroked=True, pickable=True)],
        initial_view_state=VIEW, map_provider="carto", map_style="light",
        tooltip={"html": "<b>{station_name}</b>（{lines}）<br/>下雨時進站 {info}<br/>{cl}", "style": {"fontSize": "13px"}},
    )
    left, right = st.columns([1.3, 1])
    with left:
        st.pydeck_chart(deck, height=600)
        st.caption("紅＝下雨時人變少、藍＝變多（或減少得少）；圓越大差越多。灰點＝下雨時段太少。")
    with right:
        ok = m.dropna(subset=[col]).sort_values(col)
        show = lambda x: x[["station_name", col, "cl"]].rename(columns={"station_name": "車站", col: "變化", "cl": "分群"})  # noqa: E731
        cfg = {"變化": st.column_config.NumberColumn(format="percent")}
        st.markdown("**下降最多 10 站**")
        st.dataframe(show(ok.head(10)), hide_index=True, width="stretch", column_config=cfg)
        st.markdown("**下降最少／上升 10 站**")
        st.dataframe(show(ok.tail(10)[::-1]), hide_index=True, width="stretch", column_config=cfg)

    st.subheader("不同時段下雨的影響（全部車站）")
    p = slot.pivot(index="時段", columns="雨量", values="效應").reindex(slot["時段"].unique())[["小雨", "中雨", "大雨"]]
    fig = go.Figure()
    for r, c in zip(p.columns, ["#9ecae1", "#4292c6", "#08519c"]):
        fig.add_bar(y=p.index, x=p[r] * 100, name=r, orientation="h", marker_color=c,
                    hovertemplate="%{y}：%{x:+.1f}%<extra>" + r + "</extra>")
    fig.update_layout(barmode="group", height=380, xaxis_title="進站變化 %", yaxis=dict(autorange="reversed"),
                      margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h", y=1.08))
    st.plotly_chart(fig, width="stretch")
    st.caption("雨量分級（時雨量）：小雨 0.5～2.5、中雨 2.5～7.6、大雨 ≥ 7.6 mm/h（WMO 分級；氣象署的「大雨」是 1 小時 ≥ 40 mm，台北很少出現）。")
