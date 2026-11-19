"""車站分群：依工作日 24 小時進／出站曲線的「形狀」做 K-means。

資料來自 app/data/station_clusters.csv 與 cluster_profiles.csv（analysis/03_clustering.py 產生），網站不跑模型。
"""
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

DATA = Path(__file__).absolute().parent.parent / "data"
VIEW = pdk.ViewState(latitude=25.05, longitude=121.53, zoom=10.6, pitch=0)
# 與 analysis/03_clustering.py 的 PALETTE 相同，圖與網站顏色一致
PALETTE = ["#4C72B0", "#DD8452", "#55A868", "#C44E52", "#8172B3", "#937860", "#DA8BC3", "#8C8C8C"]
DESC = {
    "住宅型": "早上進站多、傍晚出站多：居民從這裡出門上班上學、晚上回家",
    "混合／轉乘型": "早晚都有進有出、兩個尖峰都不高：住商混合、轉乘大站、觀光與商圈",
    "辦公型": "早上出站、傍晚進站的尖峰都很明顯，晚上人少：純商辦區",
    "市中心商辦型": "形狀像辦公型但較緩，晚上 20～23 時仍有不少人：市中心的辦公＋商圈",
}


def rgb(h: str) -> list[int]:
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


@st.cache_data
def load() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[dict]]:
    cl = pd.read_csv(DATA / "station_clusters.csv")
    prof = pd.read_csv(DATA / "cluster_profiles.csv")
    st_ = pd.read_csv(DATA / "stations.csv")
    lines = json.loads((DATA / "lines.json").read_text(encoding="utf-8"))
    for ln in lines:
        ln["rgb"] = rgb(ln["color"])
    return cl, prof, st_, lines


cl, prof, stations, lines = load()
groups = cl[["cluster", "cluster_name"]].drop_duplicates().sort_values("cluster")
label = {r.cluster: f"{r.cluster}：{r.cluster_name}" for r in groups.itertuples()}

st.title("🧩 車站分群")
st.caption("依 2025 年工作日平均的 24 小時進站＋出站曲線（共 48 維，各站除以自己的總量，只看形狀）做 K-means，K = 4。")

st.sidebar.header("設定")
chosen = st.sidebar.multiselect("顯示的群", list(label), default=list(label), format_func=label.get)

# ---------------------------------------------------------------- 地圖
pts = stations.merge(cl, on="station_name", how="left")
pts["lines"] = pts["lines"].str.replace("|", "、", regex=False)
pts["show"] = pts["cluster"].isin(chosen)
pts["color"] = [
    rgb(PALETTE[int(c)]) + [230] if s else [190, 190, 190, 110] if pd.notna(c) else [120, 120, 120, 160]
    for c, s in zip(pts["cluster"], pts["show"])
]
pts["radius"] = [170 if s else 90 for s in pts["show"]]
pts["info"] = [
    "無 2025 年資料（2026 年新站）" if pd.isna(c) else
    f"{label[int(c)]}" + ("<br/>（無出站資料，依進站形狀指派）" if a == "entries_only" else "")
    for c, a in zip(pts["cluster"], pts["assigned_by"])
]

deck = pdk.Deck(
    layers=[
        pdk.Layer("PathLayer", lines, get_path="path", get_color="rgb", width_min_pixels=2,
                  get_width=30, opacity=0.3, pickable=False),
        pdk.Layer("ScatterplotLayer", pts, get_position=["lon", "lat"], get_radius="radius",
                  get_fill_color="color", get_line_color=[60, 60, 60, 150], line_width_min_pixels=0.5,
                  stroked=True, pickable=True, auto_highlight=True),
    ],
    initial_view_state=VIEW, map_provider="carto", map_style="light",
    tooltip={"html": "<b>{station_name}</b>（{lines}）<br/>{info}", "style": {"fontSize": "13px"}},
)

left, right = st.columns([1.15, 1])
with left:
    st.pydeck_chart(deck, height=620)
    legend = " ".join(
        f"<span style='color:{PALETTE[c]};font-size:18px'>●</span> {label[c]}（{(cl['cluster'] == c).sum()} 站）"
        for c in label
    )
    st.markdown(legend, unsafe_allow_html=True)

# ---------------------------------------------------------------- 各群平均曲線
with right:
    hours = list(range(24))
    for c in chosen:
        p = prof[prof["cluster"] == c].sort_values("hour")
        fig = go.Figure()
        fig.add_scatter(x=hours, y=p["entries_share"] * 100, name="進站", mode="lines",
                        line=dict(color=PALETTE[c], width=3))
        fig.add_scatter(x=hours, y=p["exits_share"] * 100, name="出站", mode="lines",
                        line=dict(color="#333", width=2, dash="dash"))
        fig.update_layout(
            title=dict(text=f"{label[c]}（{(cl['cluster'] == c).sum()} 站）", font=dict(size=15)),
            height=230, margin=dict(l=10, r=10, t=40, b=10),
            xaxis=dict(title="時段（時）", dtick=3, range=[0, 23]),
            yaxis=dict(title="佔全日 %", range=[0, 15]),
            legend=dict(orientation="h", y=1.15, x=1, xanchor="right"),
        )
        st.plotly_chart(fig, width="stretch")
        st.caption(DESC.get(groups.set_index("cluster").loc[c, "cluster_name"], ""))

# ---------------------------------------------------------------- 成員表
st.subheader("各群車站")
for c in chosen:
    m = cl[cl["cluster"] == c].sort_values("silhouette", ascending=False, na_position="last")
    names = [n + ("＊" if a == "entries_only" else "") for n, a in zip(m["station_name"], m["assigned_by"])]
    st.markdown(f"**{label[c]}**（依 silhouette 由高到低，越前面越典型）：" + "、".join(names))

st.caption("＊ 2023-05-23 起環狀線營運權移轉新北捷運，北捷資料沒有純環狀線站的出站人次；"
           "這 10 站不參與分群，只用進站曲線指派到最像的群，可信度較低。"
           "灰色深點＝2025 年尚未通車的車站。")
