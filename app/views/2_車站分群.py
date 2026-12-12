"""車站分群：依工作日 24 小時進／出站曲線的「形狀」做 K-means。

資料來自 app/data/station_clusters.csv 與 cluster_profiles.csv（analysis/03_clustering.py 產生），網站不跑模型。
"""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui

cl, prof, stations = ui.load_csv("station_clusters.csv"), ui.load_csv("cluster_profiles.csv"), ui.load_stations()
groups = cl[["cluster", "cluster_name"]].drop_duplicates().sort_values("cluster")
label = {r.cluster: f"{r.cluster}：{r.cluster_name}" for r in groups.itertuples()}

ui.header("🧩", "車站分群", "依工作日 24 小時進站＋出站曲線的形狀，用 K-means 把車站分成 4 群。")

st.sidebar.header("篩選")
chosen = st.sidebar.multiselect("顯示的群", list(label), default=list(label), format_func=label.get)

# ---------------------------------------------------------------- 地圖
pts = stations.merge(cl, on="station_name", how="left")
pts["lines"] = pts["lines"].str.replace("|", "、", regex=False)
pts["show"] = pts["cluster"].isin(chosen)
pts["color"] = [
    ui.rgb(ui.CLUSTER_COLORS[int(c)]) + [230] if s else [190, 190, 190, 110] if pd.notna(c) else [120, 120, 120, 160]
    for c, s in zip(pts["cluster"], pts["show"])
]
pts["radius"] = [170 if s else 90 for s in pts["show"]]
pts["info"] = [
    "無 2025 年資料（2026 年新站）" if pd.isna(c) else
    f"{label[int(c)]}" + ("<br/>（無出站資料，依進站形狀指派）" if a == "entries_only" else "")
    for c, a in zip(pts["cluster"], pts["assigned_by"])
]

left, right = st.columns([1.15, 1])
with left:
    ui.station_map(pts, "<b>{station_name}</b>（{lines}）<br/>{info}", height=620)
    legend = " ".join(
        f"<span style='color:{ui.CLUSTER_COLORS[c]};font-size:18px'>●</span> {label[c]}（{(cl['cluster'] == c).sum()} 站）"
        for c in label
    )
    st.markdown(legend, unsafe_allow_html=True)

# ---------------------------------------------------------------- 各群平均曲線
with right:
    for c in chosen:
        p = ui.service_hours(prof[prof["cluster"] == c])
        fig = go.Figure()
        fig.add_scatter(x=p["sh"], y=p["entries_share"] * 100, name="進站", mode="lines",
                        line=dict(color=ui.CLUSTER_COLORS[c], width=3), hovertemplate="%{y:.1f}%")
        fig.add_scatter(x=p["sh"], y=p["exits_share"] * 100, name="出站", mode="lines",
                        line=dict(color="#333", width=2, dash="dash"), hovertemplate="%{y:.1f}%")
        ui.style(fig, f"{label[c]}（{(cl['cluster'] == c).sum()} 站）", height=250,
                 xaxis={**ui.HOUR_AXIS, "title": None}, yaxis=dict(title="佔全日 %", range=[0, 15]))
        st.plotly_chart(fig, width="stretch")
        st.caption(ui.CLUSTER_DESC.get(groups.set_index("cluster").loc[c, "cluster_name"], ""))
    if not chosen:
        st.info("請在左側選擇至少一群")

# ---------------------------------------------------------------- 成員表
st.subheader("各群車站")
for c in chosen:
    m = cl[cl["cluster"] == c].sort_values("silhouette", ascending=False, na_position="last")
    names = [n + ("＊" if a == "entries_only" else "") for n, a in zip(m["station_name"], m["assigned_by"])]
    st.markdown(f"**{label[c]}**（依 silhouette 由高到低，越前面越典型）：" + "、".join(names))

st.caption("＊ 沒有出站資料的環狀線站，只用進站曲線指派到最像的群，可信度較低。灰色深點＝2025 年尚未通車的車站。")

ui.footer(f"""
- 資料：2025 年工作日平均。每站有 48 個數字（24 小時進站＋24 小時出站），除以該站總量後只比較「形狀」，不比大小
- K-means，K = 4：在 4～6 群之中 silhouette 最高（0.343）。K = 2 的分數更高，但只會切成住宅與辦公兩半，太粗
- 群名是看平均曲線後人工命名的
- {ui.RING_NOTE}純環狀線 10 站因此不參與分群
""")
