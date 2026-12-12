# %% [markdown]
# # 06 疫情前後比較
# 1. 恢復率＝2025 年運量 ÷ 2019 年運量（疫情前最後一整年 vs 最近一個完整日曆年；運量＝進站＋出站）
# 2. 2021 年三級警戒（雙北 2021-05-15～07-26）：各站相對警戒前的降幅
#    基準＝同一年 2021-03-02～05-07 的一般日（不含國定假日、補班日），平日與週末分開算，再以 5:2 合成一週
#    → 用同一年春天當基準，不會混入 2019～2021 之間車站本身的成長或衰退
# 不能比較／要標示的站：
#    - 純環狀線 10 站（2020-01-31 通車）、廣慈/奉天宮（2026 通車）：沒有 2019 年基準 → 排除恢復率
#    - 板橋、大坪林、景安、頭前庄：環狀線轉乘站。2023-05-23 起搭往純環狀線車站的旅次不在資料裡，
#      2019 年也還沒有環狀線 → 恢復率可能偏低，標為「參考」，不列入成長／衰退排名
# 執行：.venv\Scripts\python.exe analysis/06_covid.py
# 輸出：outputs/figures/06a～06d、app/data/covid_recovery.csv、covid_monthly.csv

# %% 設定
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).absolute().parent.parent if "__file__" in globals() else Path.cwd()
DATA, PROC, FIG = ROOT / "app" / "data", ROOT / "data" / "processed", ROOT / "outputs" / "figures"
plt.rcParams["font.family"] = ["Microsoft JhengHei", "sans-serif"]
plt.rcParams["axes.unicode_minus"] = False
UP, DOWN, MID = "#257de0", "#c0392b", "#b5b5b5"          # 超過 100%、低於 80%、介於中間
CLUSTER_COLORS = {"住宅型": "#257de0", "混合／轉乘型": "#f2a600", "辦公型": "#00b894", "市中心商辦型": "#c0392b"}
BASE_Y, NOW_Y = 2019, 2025
ALERT = ("2021-05-15", "2021-07-26")
PRE = ("2021-03-02", "2021-05-07")
RING_TRANSFER = ["板橋", "大坪林", "景安", "頭前庄"]


def save(fig, name):
    fig.tight_layout()
    fig.savefig(FIG / name, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"→ 輸出 outputs/figures/{name}")


# %% 每站每天運量
d = pd.read_parquet(DATA / "station_hour_daily.parquet", columns=["date", "station", "entries", "exits"])
g = d.groupby(["date", "station"], observed=True)[["entries", "exits"]].sum().reset_index()
g["station"] = g["station"].astype(str)
g["date"] = pd.to_datetime(g["date"])
hol = pd.read_csv(PROC / "holidays.csv", parse_dates=["date"])
g = g.merge(hol[["date", "is_holiday"]], on="date")
g["vol"] = g["entries"] + g["exits"]
g["year"] = g["date"].dt.year
g["weekend"] = g["date"].dt.day_of_week >= 5
g["normal"] = g["weekend"] == g["is_holiday"]        # 一般日：平日上班、週末放假

# %% 1. 恢復率
def per_day(mask):
    """每站平均每日運量（有營運的天數當分母）"""
    x = g[mask & (g["entries"] > 0)]
    return x.groupby("station")["vol"].mean()

r = pd.DataFrame({
    "vol_2019": per_day(g["year"] == BASE_Y), "vol_2025": per_day(g["year"] == NOW_Y),
    "wd_2019": per_day((g["year"] == BASE_Y) & ~g["is_holiday"]), "wd_2025": per_day((g["year"] == NOW_Y) & ~g["is_holiday"]),
    "hd_2019": per_day((g["year"] == BASE_Y) & g["is_holiday"]), "hd_2025": per_day((g["year"] == NOW_Y) & g["is_holiday"]),
    "last12": per_day(g["date"] >= g["date"].max() - pd.DateOffset(years=1) + pd.Timedelta(days=1)),
})
r["recovery"] = r["vol_2025"] / r["vol_2019"]
r["recovery_workday"] = r["wd_2025"] / r["wd_2019"]
r["recovery_holiday"] = r["hd_2025"] / r["hd_2019"]
r["recovery_last12"] = r["last12"] / r["vol_2019"]
r["status"] = np.where(r["vol_2019"].isna(), "no_baseline", np.where(r.index.isin(RING_TRANSFER), "ring_transfer", "ok"))

# %% 2. 三級警戒的降幅
def week_avg(period):
    x = g[g["date"].between(*map(pd.Timestamp, period)) & g["normal"] & (g["entries"] > 0)]
    p = x.groupby(["station", "weekend"])["vol"].mean().unstack()
    return p[False], p[True], (p[False] * 5 + p[True] * 2) / 7

pre_wd, pre_we, pre = week_avg(PRE)
al_wd, al_we, al = week_avg(ALERT)
r["alert_change"], r["alert_workday"], r["alert_weekend"] = al / pre - 1, al_wd / pre_wd - 1, al_we / pre_we - 1
r["pre_alert"] = pre

st = pd.read_csv(DATA / "stations.csv").set_index("station_name")
cl = pd.read_csv(DATA / "station_clusters.csv").set_index("station_name")["cluster_name"]
r = r.join(st[["lat", "lon", "lines"]]).join(cl)
ok, comp = r[r["status"] == "ok"], r[r["status"] != "no_baseline"]

sysv = g.groupby(["year"])["entries"].sum()
print(f"全系統進站恢復率 {sysv[NOW_Y] / sysv[BASE_Y]:.1%}；可比較 {len(comp)} 站（其中 {len(RING_TRANSFER)} 站為環狀線轉乘站，僅供參考）；"
      f"沒有基準 {(r['status'] == 'no_baseline').sum()} 站")
print(f"恢復率中位數 {comp['recovery'].median():.1%}；超過 100%：{(comp['recovery'] > 1).sum()} 站；低於 80%：{(comp['recovery'] < .8).sum()} 站")
print(f"工作日中位數 {comp['recovery_workday'].median():.1%}、放假日中位數 {comp['recovery_holiday'].median():.1%}")
cols = ["vol_2019", "vol_2025", "recovery", "recovery_workday", "recovery_holiday", "recovery_last12", "cluster_name"]
srt = ok.sort_values("recovery")
print("\n成長最多 10 站\n", srt.tail(10)[::-1][cols].round(3).to_string())
print("\n衰退最多 10 站\n", srt.head(10)[cols].round(3).to_string())
print("\n環狀線轉乘站（參考）\n", r.loc[RING_TRANSFER, cols].round(3).to_string())
print("\n依分群（恢復率中位數）\n", comp.groupby("cluster_name")[["recovery", "recovery_workday", "recovery_holiday", "alert_change", "alert_workday", "alert_weekend"]].median().round(3).to_string())
print(f"改用最近 12 個月當分子，排名相關係數（Spearman）{ok['recovery'].corr(ok['recovery_last12'], method='spearman'):.3f}")

sysd = g.groupby(["date", "weekend", "normal"])["vol"].sum().reset_index()
def sysweek(p):
    x = sysd[sysd["date"].between(*map(pd.Timestamp, p)) & sysd["normal"]].groupby("weekend")["vol"].mean()
    return x[False], x[True], (x[False] * 5 + x[True] * 2) / 7
a, b = sysweek(PRE), sysweek(ALERT)
print(f"\n三級警戒全系統：平日 {b[0] / a[0] - 1:+.1%}、週末 {b[1] / a[1] - 1:+.1%}、全週 {b[2] / a[2] - 1:+.1%}")
big = r[r["pre_alert"].notna()].sort_values("alert_change")
ac = ["pre_alert", "alert_change", "alert_workday", "alert_weekend", "cluster_name"]
print("掉最多 10 站\n", big.head(10)[ac].round(3).to_string())
print("最抗跌 10 站\n", big.tail(10)[::-1][ac].round(3).to_string())
print(f"三級警戒降幅 vs 2025 恢復率 Spearman = {ok['alert_change'].corr(ok['recovery'], method='spearman'):.2f}")

# %% 3. 各群逐月指數：相對 2019 年同月（同一組 108 站）
m = g[g["station"].isin(comp.index) & (g["date"] <= g["date"].max())].copy()
m["cluster_name"] = m["station"].map(cl)
m["month"] = m["date"].dt.to_period("M")
allm = pd.concat([m, m.assign(cluster_name="全部")])
mm = (allm.groupby(["cluster_name", "month"])["vol"].sum() / allm.groupby(["cluster_name", "month"])["date"].nunique()).rename("v").reset_index()
mm["mo"], mm["yr"] = mm["month"].dt.month, mm["month"].dt.year
b19 = mm[mm["yr"] == BASE_Y].set_index(["cluster_name", "mo"])["v"]
mm["index"] = mm["v"] / b19.reindex(pd.MultiIndex.from_frame(mm[["cluster_name", "mo"]])).to_numpy()
mm = mm[mm["yr"] >= BASE_Y]
print("\n各群年平均指數（2019 = 1）\n", mm.groupby(["yr", "cluster_name"])["index"].mean().unstack().round(3).to_string())

# %% 圖
lines = json.loads((DATA / "lines.json").read_text(encoding="utf-8"))
def base_map(ax):
    for ln in lines:
        p = np.array(ln["path"])
        ax.plot(p[:, 0], p[:, 1], color=ln["color"], lw=2, alpha=.3, zorder=1)
    ax.set_aspect(1 / np.cos(np.radians(25.05)))
    ax.axis("off")

fig, ax = plt.subplots(figsize=(10, 10.5))
base_map(ax)
col = np.select([comp["recovery"] > 1, comp["recovery"] < .8], [UP, DOWN], MID)
ax.scatter(comp["lon"], comp["lat"], c=col, s=25 + 600 * (comp["recovery"] - 1).abs(), edgecolor="white", lw=.8, zorder=3)
nb = r[r["status"] == "no_baseline"]
ax.scatter(nb["lon"], nb["lat"], s=22, facecolor="white", edgecolor="#888", zorder=3)
for n, x in pd.concat([srt.head(10), srt.tail(10)]).iterrows():
    side = -1 if n in ("南港", "萬芳醫院", "動物園", "南港軟體園區", "北門", "西門", "台電大樓") else 1
    ax.annotate(f"{n} {x['recovery']:.0%}", (x["lon"], x["lat"]), xytext=(9 * side, 5), textcoords="offset points",
                ha="left" if side > 0 else "right", fontsize=8.5, zorder=4)
for c, l in [(UP, "超過 100%"), (MID, "80%～100%"), (DOWN, "低於 80%")]:
    ax.scatter([], [], c=c, s=70, label=l)
ax.scatter([], [], facecolor="white", edgecolor="#888", s=22, label="2019 年之後才通車（無基準）")
ax.legend(title="恢復率（圓越大，離 100% 越遠）", loc="upper right")
ax.set_title(f"各站恢復率：{NOW_Y} 年運量 ÷ {BASE_Y} 年運量（標出成長、衰退最多各 10 站）")
save(fig, "06a_recovery_map.png")

fig, axes = plt.subplots(1, 2, figsize=(12, 4.6))
for ax, x, t in [(axes[0], srt.tail(10), "成長最多 10 站"), (axes[1], srt.head(10)[::-1], "衰退最多 10 站")]:
    v = (x["recovery"] - 1) * 100
    bars = ax.barh(x.index, v, color=np.select([x["recovery"] > 1, x["recovery"] < .8], [UP, DOWN], MID), height=.65)
    ax.bar_label(bars, fmt="%+.0f%%", padding=3, fontsize=9)
    ax.set(title=t, xlabel=f"{NOW_Y} 相對 {BASE_Y} 的變化 %")
    ax.margins(x=.15)
    ax.grid(alpha=.3, axis="x")
fig.suptitle("疫情前後運量變化（進站＋出站；不含環狀線轉乘站）")
save(fig, "06b_growth_decline.png")

fig, ax = plt.subplots(figsize=(12, 4.8))
for c, k in CLUSTER_COLORS.items():
    x = mm[mm["cluster_name"] == c]
    ax.plot(x["month"].dt.to_timestamp(), x["index"] * 100, color=k, lw=2, label=c)
ax.axhline(100, color="black", lw=.7)
ax.axvspan(*map(pd.Timestamp, ALERT), color="#999", alpha=.2, label="三級警戒")
ax.set(title="各類車站逐月運量，相對 2019 年同月", ylabel="2019 年同月 = 100", ylim=(0, 125))
ax.legend(ncol=5, loc="lower right", fontsize=9)
ax.grid(alpha=.3)
save(fig, "06c_cluster_index.png")

fig, axes = plt.subplots(1, 2, figsize=(12, 4.6))
for ax, x, t in [(axes[0], big.head(10)[::-1], "掉最多 10 站"), (axes[1], big.tail(10), "最抗跌 10 站")]:
    bars = ax.barh(x.index, x["alert_change"] * 100, color=x["cluster_name"].map(CLUSTER_COLORS).fillna(MID), height=.65)
    ax.bar_label(bars, fmt="%.0f%%", padding=3, fontsize=9)
    ax.set(title=t, xlabel="相對 2021 年 3～5 月初的變化 %", xlim=(-105, 0))
    ax.grid(alpha=.3, axis="x")
fig.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=k) for k in CLUSTER_COLORS.values()], labels=list(CLUSTER_COLORS), ncol=4,
           loc="upper center", bbox_to_anchor=(.5, 0))
fig.suptitle(f"2021 年三級警戒期間（{ALERT[0]}～{ALERT[1]}）運量變化")
save(fig, "06d_alert_drop.png")

# %% 網站用檔
out = r.rename_axis("station_name").reset_index()
out[["station_name", "status", "vol_2019", "vol_2025", "recovery", "recovery_workday", "recovery_holiday",
     "pre_alert", "alert_change", "alert_workday", "alert_weekend", "cluster_name"]].sort_values("station_name").to_csv(
    DATA / "covid_recovery.csv", index=False, encoding="utf-8", float_format="%.4f")
mm.assign(month=mm["month"].astype(str))[["cluster_name", "month", "index"]].to_csv(DATA / "covid_monthly.csv", index=False, encoding="utf-8", float_format="%.4f")
print(f"→ 輸出 app/data/covid_recovery.csv（{len(out)} 站）、covid_monthly.csv（{len(mm)} 列）")
