# %% [markdown]
# # 03 車站分群：依「工作日 24 小時人流型態」
# 特徵：每站 24 小時進站 + 24 小時出站 = 48 維，除以該站（進＋出）總量 → 只看形狀
# 方法：K-means，用 Elbow 與 Silhouette 選 K；PCA 降 2 維畫散布圖
# 資料：app/data/station_hour_avg.parquet 的 2025 年工作日平均（src/precompute.py 產生，不必掃 OD 明細）
# 環狀線：2023-05-23 起北捷資料沒有純環狀線站的出站 → 這些站不參與 K-means，
#         改用「只看進站 24 維」指派到最近的群（assigned_by = entries_only）
# 執行：.venv\Scripts\python.exe analysis/03_clustering.py
# 輸出：outputs/figures/03a～03d、app/data/station_clusters.csv、app/data/cluster_profiles.csv

# %% 設定
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import silhouette_samples, silhouette_score

ROOT = Path(__file__).absolute().parent.parent if "__file__" in globals() else Path.cwd()
DATA = ROOT / "app" / "data"
FIG = ROOT / "outputs" / "figures"
FIG.mkdir(parents=True, exist_ok=True)
plt.rcParams["font.family"] = ["Microsoft JhengHei", "sans-serif"]
plt.rcParams["axes.unicode_minus"] = False
GRAY = "#8C8C8C"

YEAR, DAY_TYPE = 2025, "工作日"
K_RANGE = range(2, 11)
K_EXPECTED = (4, 6)        # 題目預期的範圍
K = None                   # None = 自動在 K_EXPECTED 內挑 silhouette 最高者；看完圖可手動指定
SEED = 0
CHECK = ["台電大樓", "公館", "市政府", "淡水"]

# 看完 03d 的平均曲線後人工命名（key = 排序後的群編號，見下方「群編號排序」）
#   0：早上進站尖峰（佔全日 17%）、傍晚出站尖峰 → 人「從這裡出門、回到這裡」
#   1：早晚都有進有出、兩峰都不高 → 進出平衡的混合區、轉乘大站、觀光／商圈
#   2：早上出站尖峰（18%）、傍晚進站尖峰（16%），晚間活動少 → 純商辦區
#   3：形狀像 2 但較緩、晚上 20～23 時仍有不少人 → 市中心的辦公＋商圈
CLUSTER_NAMES: dict[int, str] = {0: "住宅型", 1: "混合／轉乘型", 2: "辦公型", 3: "市中心商辦型"}

# 各群顏色：前 4 色已用程式驗證，色盲也能兩兩分辨（與 app/ui.py 的 CLUSTER_COLORS 相同）
PALETTE = ["#257de0", "#f2a600", "#00b894", "#c0392b", "#8172B3", "#937860", "#DA8BC3", "#8C8C8C", "#CCB974", "#64B5CD"]


def save(fig, name):
    fig.tight_layout()
    fig.savefig(FIG / name, dpi=150)
    plt.close(fig)
    print(f"→ 輸出 outputs/figures/{name}")


# %% 特徵矩陣
avg = pd.read_parquet(DATA / "station_hour_avg.parquet")
sel = avg[(avg["year"] == YEAR) & (avg["day_type"] == DAY_TYPE)]
n_days = int(sel["n_days"].iloc[0])
hours = list(range(24))
ent = sel.pivot_table(index="station", columns="hour", values="entries", aggfunc="sum", observed=True)
ext = sel.pivot_table(index="station", columns="hour", values="exits", aggfunc="sum", observed=True)
ent = ent.reindex(columns=hours, fill_value=0).fillna(0)
ext = ext.reindex(columns=hours, fill_value=0).fillna(0).reindex(ent.index, fill_value=0)

raw = np.hstack([ent.to_numpy(), ext.to_numpy()])            # 每站 48 維（平均每日人次）
stations = ent.index.astype(str).to_numpy()
no_exit = ext.sum(axis=1).to_numpy() == 0                       # 純環狀線站
print(f"{YEAR} 年{DAY_TYPE}：{n_days} 天，{len(stations)} 站；無出站資料（不參與分群）{no_exit.sum()} 站：")
print("  " + "、".join(stations[no_exit]))

# 正規化：每站除以自己的（進＋出）總量 → 每列總和 = 1，大站小站可以直接比形狀
X_all = raw / raw.sum(axis=1, keepdims=True)
X = X_all[~no_exit]
names = stations[~no_exit]
print(f"特徵矩陣：{X.shape[0]} 站 × {X.shape[1]} 維；每列和 min={X.sum(1).min():.6f} max={X.sum(1).max():.6f}")

# %% 選 K：Elbow（inertia）與 Silhouette
rows = []
for k in K_RANGE:
    km = KMeans(n_clusters=k, n_init=50, random_state=SEED).fit(X)
    rows.append({"k": k, "inertia": km.inertia_, "silhouette": silhouette_score(X, km.labels_)})
scan = pd.DataFrame(rows).set_index("k")
print(scan.round(4).to_string())

if K is None:
    K = int(scan.loc[K_EXPECTED[0]:K_EXPECTED[1], "silhouette"].idxmax())
print(f"選定 K = {K}（全範圍 silhouette 最高為 K={int(scan['silhouette'].idxmax())}）")

fig, ax = plt.subplots(figsize=(6.5, 4.2))
ax.plot(scan.index, scan["inertia"], "o-", color=PALETTE[0])
ax.axvline(K, color=PALETTE[3], ls="--", lw=1)
ax.text(K, scan["inertia"].max(), f" 選定 K={K}", color=PALETTE[3], va="top")
ax.set(title=f"Elbow method：群內平方和 vs K（{YEAR} {DAY_TYPE}，{len(X)} 站）", xlabel="K（群數）", ylabel="Inertia（群內平方和）")
ax.grid(alpha=.3)
save(fig, "03a_elbow.png")

fig, ax = plt.subplots(figsize=(6.5, 4.2))
ax.axvspan(K_EXPECTED[0] - .5, K_EXPECTED[1] + .5, color=GRAY, alpha=.12, label="預期範圍 4～6")
ax.plot(scan.index, scan["silhouette"], "o-", color=PALETTE[2])
for k, v in scan["silhouette"].items():
    ax.annotate(f"{v:.3f}", (k, v), xytext=(0, 6), textcoords="offset points", ha="center", fontsize=8)
ax.axvline(K, color=PALETTE[3], ls="--", lw=1, label=f"選定 K={K}")
ax.set(title="Silhouette score vs K（越高代表分得越開）", xlabel="K（群數）", ylabel="平均 Silhouette")
ax.set_ylim(scan["silhouette"].min() - .03, scan["silhouette"].max() + .04)
ax.legend(fontsize=9)
ax.grid(alpha=.3)
save(fig, "03b_silhouette.png")

# %% 最終模型＋群編號排序（依群中心「早上 7～8 時進站佔比」由高到低 → 0 號最像住宅區）
km = KMeans(n_clusters=K, n_init=50, random_state=SEED).fit(X)
am_share = km.cluster_centers_[:, [7, 8]].sum(axis=1)
order = np.argsort(-am_share)                 # order[新編號] = 舊編號
remap = {old: new for new, old in enumerate(order)}
labels = np.array([remap[c] for c in km.labels_])
centers = km.cluster_centers_[order]
sil = silhouette_samples(X, labels)
names_of = {c: CLUSTER_NAMES.get(c, f"第 {c} 群") for c in range(K)}
print(f"K={K} 平均 silhouette = {sil.mean():.3f}")

# 環狀線站：只比較進站形狀（以進站總量重新正規化）與群中心的進站部分
ent_share_c = centers[:, :24] / centers[:, :24].sum(axis=1, keepdims=True)
y_ent = raw[no_exit, :24] / raw[no_exit, :24].sum(axis=1, keepdims=True)
d = ((y_ent[:, None, :] - ent_share_c[None, :, :]) ** 2).sum(axis=2)
y_labels = d.argmin(axis=1)

# %% PCA 降到 2 維
pca = PCA(n_components=2, random_state=SEED).fit(X)
P = pca.transform(X)
ev = pca.explained_variance_ratio_
print(f"PCA 解釋變異：PC1 {ev[0]:.1%}、PC2 {ev[1]:.1%}，合計 {ev.sum():.1%}")
# 環狀線站沒有完整 48 維，放不進同一張 PCA 圖 → 只出現在 CSV 與網站，散布圖不畫

fig, ax = plt.subplots(figsize=(13, 10))
for c in range(K):
    m = labels == c
    ax.scatter(P[m, 0], P[m, 1], s=40, color=PALETTE[c], label=f"{c}：{names_of[c]}（{m.sum()} 站）",
               edgecolor="white", lw=.5, zorder=3)
for (x, y), n, c in zip(P, names, labels):
    bold = n in CHECK
    ax.annotate(n, (x, y), xytext=(3, 2), textcoords="offset points", fontsize=9 if bold else 7,
                color="black" if bold else "#444", fontweight="bold" if bold else "normal")
ax.set(xlabel=f"PC1（解釋 {ev[0]:.1%} 變異）", ylabel=f"PC2（解釋 {ev[1]:.1%} 變異）",
       title=f"車站 24 小時人流型態 PCA 散布圖（{YEAR} {DAY_TYPE}，K={K}；粗體＝驗證站；不含無出站資料的 {no_exit.sum()} 個環狀線站）")
ax.legend(loc="best", fontsize=10)
ax.grid(alpha=.25)
save(fig, "03c_pca.png")

# %% 每群平均曲線
ncol = min(K, 3)
nrow = int(np.ceil(K / ncol))
fig, axes = plt.subplots(nrow, ncol, figsize=(5.2 * ncol, 3.8 * nrow), sharey=True, squeeze=False)
for c, ax in enumerate(axes.flat):
    if c >= K:
        ax.axis("off")
        continue
    m = labels == c
    for row in X[m]:
        ax.plot(hours, row[:24] * 100, color=PALETTE[c], alpha=.12, lw=.7)
    ax.plot(hours, centers[c, :24] * 100, color=PALETTE[c], lw=2.4, label="進站")
    ax.plot(hours, centers[c, 24:] * 100, color="black", lw=1.8, ls="--", label="出站")
    ex = "、".join(names[m][np.argsort(-sil[m])][:5])
    ax.set_title(f"{c}：{names_of[c]}（{m.sum()} 站）\n例：{ex}", fontsize=10)
    ax.set_xticks(range(0, 24, 3))
    ax.grid(alpha=.3)
    ax.set_xlabel("時段（時）")
    if c % ncol == 0:
        ax.set_ylabel("佔該站全日進＋出的 %")
    if c == 0:
        ax.legend(fontsize=9)
fig.suptitle(f"各群平均 24 小時曲線（{YEAR} {DAY_TYPE}；淡色線＝成員站的進站曲線）", fontsize=13)
save(fig, "03d_cluster_profiles.png")

# %% 每群摘要（判讀用）
summ = []
for c in range(K):
    cc = centers[c]
    summ.append({
        "群": c, "站數": int((labels == c).sum()),
        "早進7-8%": cc[[7, 8]].sum() * 100, "早出7-8%": cc[[24 + 7, 24 + 8]].sum() * 100,
        "晚進17-18%": cc[[17, 18]].sum() * 100, "晚出17-18%": cc[[24 + 17, 24 + 18]].sum() * 100,
        "夜間20-23%": (cc[20:24].sum() + cc[44:48].sum()) * 100,
        "代表站": "、".join(names[labels == c][np.argsort(-sil[labels == c])][:8]),
    })
print(pd.DataFrame(summ).round(1).to_string(index=False))
for c in range(K):
    print(f"第 {c} 群全部：{'、'.join(sorted(names[labels == c]))}")
print("環狀線站（依進站形狀指派）：" + "、".join(f"{n}→{c}" for n, c in zip(stations[no_exit], y_labels)))

# %% 驗證：台電大樓、公館、市政府、淡水
dist = np.sqrt(((X[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2))
for s in CHECK:
    i = int(np.where(names == s)[0][0])
    c = labels[i]
    others = np.where(labels == c)[0]
    near = others[np.argsort(((X[others] - X[i]) ** 2).sum(axis=1))][1:6]
    print(f"{s}：第 {c} 群（{names_of[c]}），silhouette {sil[i]:.3f}，到本群中心 {dist[i, c]:.4f}、"
          f"次近群 {np.argsort(dist[i])[1]}（{np.sort(dist[i])[1]:.4f}）；最像的站：{'、'.join(names[near])}")
    print(f"   早進7-8 {X[i, [7, 8]].sum():.1%}、早出7-8 {X[i, [31, 32]].sum():.1%}、"
          f"晚進17-18 {X[i, [17, 18]].sum():.1%}、晚出17-18 {X[i, [41, 42]].sum():.1%}")

# %% 輸出網站用檔
out = pd.DataFrame({
    "station_name": names, "cluster": labels, "pc1": P[:, 0].round(5), "pc2": P[:, 1].round(5),
    "assigned_by": "kmeans", "silhouette": sil.round(4),
})
ring = pd.DataFrame({"station_name": stations[no_exit], "cluster": y_labels, "pc1": np.nan, "pc2": np.nan,
                     "assigned_by": "entries_only", "silhouette": np.nan})
out = pd.concat([out, ring], ignore_index=True)
out["cluster_name"] = out["cluster"].map(names_of)
out = out[["station_name", "cluster", "cluster_name", "pc1", "pc2", "assigned_by", "silhouette"]].sort_values(["cluster", "station_name"])
out.to_csv(DATA / "station_clusters.csv", index=False, encoding="utf-8")

prof = pd.DataFrame([
    {"cluster": c, "cluster_name": names_of[c], "hour": h,
     "entries_share": round(float(centers[c, h]), 6), "exits_share": round(float(centers[c, 24 + h]), 6)}
    for c in range(K) for h in hours
])
prof.to_csv(DATA / "cluster_profiles.csv", index=False, encoding="utf-8")
print(f"→ 輸出 app/data/station_clusters.csv（{len(out)} 站）、app/data/cluster_profiles.csv（{len(prof)} 列）")
