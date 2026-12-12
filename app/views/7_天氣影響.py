"""天氣影響：下雨時各站人流怎麼變？

資料來自 app/data/weather_*.csv（analysis/07_weather.py 產生），網站不重算。
"""
import numpy as np
import plotly.graph_objects as go
import streamlit as st

import ui

cur, sens, slot = ui.load_csv("weather_station_curves.csv"), ui.load_csv("weather_sensitivity.csv"), ui.load_csv("weather_timeslot.csv")
stn = ui.load_stations()
LOSS, MID, GAIN = np.array(ui.rgb("#c0392b"), float), np.array([240, 240, 240.]), np.array(ui.rgb("#1b64be"), float)

ui.header("🌧️", "天氣影響", "比較同一站、同星期、同時段「下雨」與「無雨」的差別，季節、星期、假日都已控制。")

st.sidebar.header("篩選")
view = st.sidebar.radio("檢視", ["各站敏感度地圖", "單一車站"])

if view == "單一車站":
    names = sorted(cur["station"].unique())
    station = st.sidebar.selectbox("車站", names, index=names.index("淡水"))
    day_type = st.sidebar.radio("日子", ["工作日", "放假日"], index=1)
    direction = st.sidebar.radio("方向", list(ui.DIRECTIONS))
    col, color = ui.DIRECTIONS[direction]

    s = sens.set_index("station_name")
    if station in s.index:
        r = s.loc[station]
        m1, m2, m3, m4 = st.columns(4)
        for m, name, key in [(m1, "下雨時進站變化", "eff"), (m2, "工作日", "eff_workday"), (m3, "放假日", "eff_holiday"),
                             (m4, "工作日早尖峰", "eff_am_peak")]:
            m.metric(name, f"{r[key]:+.1%}", help="07～08 時" if key == "eff_am_peak" else "06～23 時")
    d = cur[(cur["station"] == station) & (cur["day_type"] == day_type) & (cur["dir"] == col)].sort_values("sh")
    if d.empty:
        st.info("這一站沒有這個方向的資料")
    else:
        fig = go.Figure()
        fig.add_scatter(x=d["sh"], y=d["base_mean"] * d["ratio_dry"], name="無雨", mode="lines",
                        line=dict(color=ui.BASE, width=2, dash="dash"), hovertemplate="%{y:,.0f} 人次")
        fig.add_scatter(x=d["sh"], y=d["base_mean"] * d["ratio_rain"], name="下雨", mode="lines", line=dict(color=color, width=2.5),
                        customdata=(d["ratio_rain"] / d["ratio_dry"] - 1) * 100, hovertemplate="%{y:,.0f} 人次（%{customdata:+.1f}%）")
        ui.style(fig, f"{station} {day_type}{direction}：平均每小時人次", height=430, xaxis=ui.HOUR_AXIS,
                 yaxis=dict(title="人次", rangemode="tozero"))
        st.plotly_chart(fig, width="stretch")
        st.caption("深夜的下雨樣本較少，數字比較不穩。")
else:
    COLS = {"全部（06～23 時）": "eff", "工作日": "eff_workday", "放假日": "eff_holiday", "工作日早尖峰": "eff_am_peak"}
    metric = st.sidebar.radio("時間", list(COLS))
    col = COLS[metric]
    m = stn.merge(sens, on="station_name", how="left")
    v = m[col].to_numpy()
    t = np.nan_to_num(np.clip(v / np.nanmax(np.abs(v)), -1, 1))
    a = np.abs(t)[:, None] ** 0.7
    rgb = MID * (1 - a) + np.where(t[:, None] < 0, LOSS, GAIN) * a
    rgb[np.isnan(v)] = [170, 170, 170]
    m["color"] = [[int(r), int(g), int(b), 230] for r, g, b in rgb]
    m["radius"] = np.where(np.isnan(v), 70, 120 + 380 * np.abs(t))
    m["info"] = [f"{x:+.1%}" if not np.isnan(x) else "資料不足" for x in v]
    m["cl"] = m["cluster_name"].fillna("")
    m["lines"] = m["lines"].str.replace("|", "、", regex=False)
    left, right = st.columns([1.3, 1])
    with left:
        ui.station_map(m, "<b>{station_name}</b>（{lines}）<br/>下雨時進站 {info}<br/>{cl}", height=620)
        st.caption("紅＝下雨時人變少、藍＝變多；圓越大差越多。灰點＝資料不足。")
    with right:
        ok = m.dropna(subset=[col]).sort_values(col)
        for name, part in [("減少最多的 10 站", ok.head(10)), ("增加最多的 10 站", ok.tail(10)[::-1])]:
            st.markdown(f"**{name}**")
            st.dataframe(part[["station_name", col, "cl"]].rename(columns={"station_name": "車站", col: "變化", "cl": "分群"}),
                         hide_index=True, width="stretch", height=265,
                         column_config={"變化": st.column_config.NumberColumn(format="percent")})

    p = slot.pivot(index="時段", columns="雨量", values="效應").reindex(slot["時段"].unique())[["小雨", "中雨", "大雨"]]
    fig = go.Figure()
    for r, c in zip(p.columns, ["#84b9f3", "#338ced", "#0f4a96"]):
        fig.add_bar(y=p.index, x=p[r] * 100, name=r, orientation="h", marker_color=c, text=(p[r] * 100).map("{:+.1f}%".format),
                    textposition="outside", cliponaxis=False, hovertemplate="%{y}：%{x:+.1f}%<extra>" + r + "</extra>")
    ui.style(fig, "不同時段下雨，影響一樣嗎？（全部車站進站變化）", height=520, barmode="group", hovermode="closest",
             xaxis=dict(title="變化 %", range=[-12.5, 4]), yaxis=dict(autorange="reversed"))
    st.plotly_chart(fig, width="stretch")

ui.footer(f"""
- 正常值＝同站、同方向、同星期、同時段，前後 4 週內「前 3 小時都無雨」的中位數；變化＝下雨時的「實際 ÷ 正常值」相對無雨時的差
- 下雨＝時雨量 0.5 mm 以上。小雨 0.5～2.5、中雨 2.5～7.6、大雨 7.6 mm/h 以上（WMO 分級；氣象署的「大雨」是每小時 40 mm 以上，台北很少出現）
- 期間 2017～2019、2023～2026，排除疫情、颱風假與國定假日
- 每站逐時對應最近的氣象站，距離中位數約 1.7 km；南港、新店較遠（約 5～6 km），較不準
- 這是「相關」不是「因果」：例如機車族改搭捷運只是推測，資料看不到個人的交通方式
- {ui.RING_NOTE}
""", "- 天氣：交通部中央氣象署「[CODiS 氣候觀測資料查詢服務](https://codis.cwa.gov.tw/StationData)」")
