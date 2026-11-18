# %% [markdown]
# # 02 車站散布圖
# 確認 data/processed/stations.csv 的座標與路線是否正確：畫出來應該看得出台北捷運路網的形狀。
# 執行：.venv\Scripts\python.exe analysis/02_stations_map.py

# %% 設定
import math
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).absolute().parent.parent if "__file__" in globals() else Path.cwd()
sys.path.insert(0, str(ROOT / "src"))
from stations import LINES  # noqa: E402

plt.rcParams["font.family"] = ["Microsoft JhengHei", "sans-serif"]
plt.rcParams["axes.unicode_minus"] = False

st = pd.read_csv(ROOT / "data" / "processed" / "stations.csv")
st["n_lines"] = st["lines"].str.count(r"\|") + 1
pos = st.set_index("station_name")[["lon", "lat"]]
print(f"{len(st)} 站，其中轉乘站 {(st['n_lines'] > 1).sum()} 站")

# %% 畫圖
fig, ax = plt.subplots(figsize=(10, 11))

# 1. 依路線順序把車站連成線（同一段相鄰兩站連起來）
for code, (name, color, segments) in LINES.items():
    for i, seg in enumerate(segments):
        xy = pos.loc[seg]
        ax.plot(xy["lon"], xy["lat"], color=color, lw=3, alpha=0.85, zorder=1,
                label=f"{code} {name}" if i == 0 else None)

# 2. 車站點：一般站用路線色，轉乘站用白底黑框、比較大
first_color = {code: color for code, (_, color, _) in LINES.items()}
normal = st[st["n_lines"] == 1]
transfer = st[st["n_lines"] > 1]
ax.scatter(normal["lon"], normal["lat"], s=22, c=normal["lines"].map(first_color),
           edgecolors="black", linewidths=0.4, zorder=2)
ax.scatter(transfer["lon"], transfer["lat"], s=70, c="white", edgecolors="black",
           linewidths=1.3, zorder=3, label="轉乘站")

# 3. 標註轉乘站與各線端點
termini = {seg[0] for _, _, segs in LINES.values() for seg in segs} | {seg[-1] for _, _, segs in LINES.values() for seg in segs}
for _, r in st.iterrows():
    if r["n_lines"] > 1 or r["station_name"] in termini:
        ax.annotate(r["station_name"], (r["lon"], r["lat"]), xytext=(4, 3),
                    textcoords="offset points", fontsize=7.5, zorder=4)

# 經緯度要等比例：緯度 25 度附近，經度 1 度的實際距離只有緯度 1 度的 cos(25°) ≈ 0.9 倍
ax.set_aspect(1 / math.cos(math.radians(25.05)))
ax.set_xlabel("經度")
ax.set_ylabel("緯度")
ax.set_title(f"台北捷運車站位置與路線（{len(st)} 站，轉乘站 {len(transfer)} 站）\n座標：北捷車站出入口座標取中位數")
ax.grid(alpha=0.25)
ax.legend(loc="lower right", fontsize=9)
fig.tight_layout()
out = ROOT / "outputs" / "figures" / "stations.png"
fig.savefig(out, dpi=150)
plt.close(fig)
print(f"輸出 {out.relative_to(ROOT)}")

# %% 檢查：相鄰兩站距離（太遠可能代表座標錯誤或路線順序寫錯）
def km(a, b):
    dlat = (pos.loc[a, "lat"] - pos.loc[b, "lat"]) * 111.0
    dlon = (pos.loc[a, "lon"] - pos.loc[b, "lon"]) * 111.0 * math.cos(math.radians(25.05))
    return math.hypot(dlat, dlon)


gaps = [(code, a, b, km(a, b)) for code, (_, _, segs) in LINES.items() for seg in segs for a, b in zip(seg, seg[1:])]
gaps = pd.DataFrame(gaps, columns=["線", "站A", "站B", "公里"]).sort_values("公里")
print("站距：中位數 {:.2f} km，最短 {:.2f} km（{}–{}），最長 {:.2f} km（{}–{}）".format(
    gaps["公里"].median(), *gaps.iloc[0][["公里", "站A", "站B"]], *gaps.iloc[-1][["公里", "站A", "站B"]]))
print("站距最長的 5 段：")
print(gaps.tail(5).to_string(index=False))
