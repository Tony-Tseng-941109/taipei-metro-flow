"""疫情前後：2025 年和 2019 年相比的恢復率，以及 2021 年三級警戒期間的降幅。

資料來自 app/data/covid_*.csv（analysis/06_covid.py 產生），網站不重算。
"""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui

UP, DOWN, MID = "#257de0", "#c0392b", "#b5b5b5"
rec, mon, stn = ui.load_csv("covid_recovery.csv"), ui.load_csv("covid_monthly.csv"), ui.load_stations()

st.sidebar.header("篩選")
view = st.sidebar.radio("檢視", ["恢復率（2025 ÷ 2019）", "2021 年三級警戒降幅"])
is_rec = view.startswith("恢復率")
if is_rec:
    cols = {"全部": "recovery", "工作日": "recovery_workday", "放假日": "recovery_holiday"}
else:
    cols = {"全部": "alert_change", "平日": "alert_workday", "週末": "alert_weekend"}
col = cols[st.sidebar.radio("日子", list(cols))]

ui.header("😷", "疫情前後比較", "哪些站的人回來了，哪些站沒有？" if is_rec else "雙北三級警戒（2021-05-15～07-26）期間，哪些站掉最多、哪些站相對抗跌？")

m = stn.merge(rec, on="station_name", how="left")
m["lines"] = m["lines"].str.replace("|", "、", regex=False)
v = m[col]
comparable = v.notna() & ((m["status"] != "no_baseline") | (not is_rec))

# ---------------------------------------------------------------- 數字卡片
x = m[comparable]
c1, c2, c3 = st.columns(3)
if is_rec:
    c1.metric("中位數恢復率", f"{x[col].median():.1%}")
    c2.metric("超過 100%", f"{(x[col] > 1).sum()} 站")
    c3.metric("低於 80%", f"{(x[col] < 0.8).sum()} 站")
else:
    lo, hi = x.loc[x[col].idxmin()], x.loc[x[col].idxmax()]
    c1.metric("中位數降幅", f"{x[col].median():.0%}")
    c2.metric(f"掉最多：{lo['station_name']}", f"{lo[col]:.0%}")
    c3.metric(f"最抗跌：{hi['station_name']}", f"{hi[col]:.0%}")

# ---------------------------------------------------------------- 地圖與排名
if is_rec:
    m["color"] = [ui.rgb(UP if a > 1 else DOWN if a < 0.8 else MID) + [235] if ok else [255, 255, 255, 235] for a, ok in zip(v, comparable)]
    m["radius"] = np.where(comparable, 110 + 900 * (v - 1).abs().fillna(0), 80)
    m["info"] = [f"恢復率 {a:.0%}" + ("（環狀線轉乘站，可能低估）" if s == "ring_transfer" else "") if ok else "2019 年之後才通車，沒有比較基準"
                 for a, ok, s in zip(v, comparable, m["status"])]
    legend = [(UP, "超過 100%"), (MID, "80%～100%"), (DOWN, "低於 80%"), ("#ffffff", "沒有 2019 年基準")]
    rank = m[m["status"] == "ok"].sort_values(col)
    titles = ("成長最多的 10 站", "衰退最多的 10 站")
    show = rank.assign(val=rank[col] - 1)
else:
    # 全部都是下降 → 單一色相，越深掉越多（固定範圍 -60%～-95%，切換平日／週末可以互相比較）
    t = ((-v - 0.60) / 0.35).clip(0, 1).fillna(0)
    light, dark = np.array([250, 205, 190]), np.array([125, 20, 20])
    m["color"] = [[*(light + (dark - light) * a).astype(int).tolist(), 235] if ok else [255, 255, 255, 235] for a, ok in zip(t, comparable)]
    m["radius"] = np.where(comparable, 120 + 200 * t, 80)
    m["info"] = [f"警戒期間 {a:.0%}" if ok else "當時尚未通車" for a, ok in zip(v, comparable)]
    legend = [("#facdbe", "約 -60%"), ("#bb7069", "約 -78%"), ("#7d1414", "-95% 以上"), ("#ffffff", "當時尚未通車")]
    rank = m[comparable].sort_values(col)
    titles = ("最抗跌的 10 站", "掉最多的 10 站")
    show = rank.assign(val=rank[col])

left, right = st.columns([1.3, 1])
with left:
    ui.station_map(m, "<b>{station_name}</b>（{lines}）<br/>{info}", height=620)
    st.markdown("　".join(f"<span style='display:inline-block;width:12px;height:12px;border-radius:6px;border:1px solid #888;background:{c}'></span> {t}"
                          for c, t in legend), unsafe_allow_html=True)
with right:
    for title, part in [(titles[0], show.tail(10)[::-1]), (titles[1], show.head(10))]:
        st.markdown(f"**{title}**")
        st.dataframe(part.assign(val=part["val"] * 100)[["station_name", "val", "cluster_name"]].rename(columns={"station_name": "車站", "val": "變化", "cluster_name": "分群"}),
                     hide_index=True, width="stretch", height=265, column_config={"變化": st.column_config.NumberColumn(format="%+.1f%%")})
    if is_rec:
        st.caption("排名不含 4 個環狀線轉乘站（板橋、大坪林、景安、頭前庄）：搭往環狀線的旅次不在資料裡，數字可能低估。")

# ---------------------------------------------------------------- 逐月走勢
fig = go.Figure()
for name, color in zip(ui.CLUSTER_DESC, ["#257de0", "#f2a600", "#00b894", "#c0392b"]):
    p = mon[mon["cluster_name"] == name]
    fig.add_scatter(x=pd.to_datetime(p["month"]), y=p["index"] * 100, name=name, mode="lines", line=dict(color=color, width=2),
                    hovertemplate="%{y:.0f}")
fig.add_hline(y=100, line=dict(color=ui.BASE, width=1, dash="dash"))
fig.add_vrect(x0="2021-05-15", x1="2021-07-26", fillcolor="#888", opacity=0.18, line_width=0, annotation_text="三級警戒", annotation_position="top")
ui.style(fig, "各類車站的逐月運量（2019 年同月＝100）", height=400, xaxis=dict(tickformat="%Y-%m"), yaxis=dict(title="指數", range=[0, 125]))
st.plotly_chart(fig, width="stretch")
st.caption("1、2 月會忽高忽低，因為每年春節落在不同月份。")

# ---------------------------------------------------------------- 可能原因
if is_rec:
    st.subheader("為什麼這些站變多或變少？")
    st.markdown("""
| 車站 | 變化 | 可能原因 | 依據 |
|---|---:|---|---|
| 南港軟體園區 | +57% | [LaLaport 南港 2025-03-20 開幕](https://news.tvbs.com.tw/life/2788829)，離車站步行 1 分鐘 | 2025 年第 2 季起每日運量從 1.26 萬跳到 1.63 萬，時間吻合 |
| 國父紀念館 | +20% | [臺北大巨蛋](https://news.tvbs.com.tw/sports/2411048)的球賽、演唱會與周邊百貨 | 放假日 +45%，工作日只有 +10% |
| 紅樹林 | +30% | [淡海新市鎮人口增加](https://www.ctee.com.tw/news/20260417701018-431401)，居民搭輕軌到這裡轉乘 | 工作日 +40%，放假日只有 +9%，是通勤人潮 |
| 劍潭 | -21% | [2025 年來台旅客 857 萬人次](https://www.cna.com.tw/news/ahel/202601260266.aspx)，約為 [2019 年 1,186 萬](https://city.gvm.com.tw/article/123496)的 72%，士林夜市是觀光熱點 | 放假日 -25%，疫情時掉下去後停在低點 |
""")
    st.caption("這些是時間與型態吻合的推測，不能證明因果。其他車站沒有找到夠直接的資料，所以不列。")

ui.footer(f"""
- 運量＝進站＋出站，以每站實際營運天數算平均每日。恢復率＝2025 年 ÷ 2019 年，兩年都是完整一年
- 三級警戒的基準是同一年 2021-03-02～05-07 的一般日（不含國定假日），平日與週末分開算，再以 5：2 合成一週
- 2020 年以後才通車的環狀線 10 站與廣慈/奉天宮沒有 2019 年基準，不計算恢復率
- 逐月走勢只用 2019 年就有的 108 站
- {ui.RING_NOTE}
""", "- 來台旅客：2025 年 857 萬、2019 年 1,186 萬人次，觀光署統計，引自[中央社](https://www.cna.com.tw/news/ahel/202601260266.aspx)與[遠見](https://city.gvm.com.tw/article/123496)")
