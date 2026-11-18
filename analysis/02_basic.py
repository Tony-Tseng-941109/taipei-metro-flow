# %% [markdown]
# # 02 基礎統計分析
# 6 張圖：每日總運量、工作日 vs 放假日 24 小時曲線、前 20 大車站、前 20 大 OD 組合、
# 星期×時段熱力圖、早晚進站比（住宅區 vs 辦公區）。
# 執行：.venv\Scripts\python.exe analysis/02_basic.py --start 2025-01-01 --end 2025-12-31
# 查詢邏輯都在 src/analysis.py（網站共用），這裡只負責畫圖與印出關鍵數字。

# %% 設定
import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import numpy as np
import pandas as pd
from matplotlib.colors import TwoSlopeNorm

ROOT = Path(__file__).absolute().parent.parent if "__file__" in globals() else Path.cwd()
sys.path.insert(0, str(ROOT / "src"))
import analysis as A  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--start", default="2025-01-01")
parser.add_argument("--end", default="2025-12-31")
args, _ = parser.parse_known_args()
S, E = args.start, args.end
PERIOD = f"{S} ～ {E}"

FIG = ROOT / "outputs" / "figures"
FIG.mkdir(parents=True, exist_ok=True)
plt.rcParams["font.family"] = ["Microsoft JhengHei", "sans-serif"]
plt.rcParams["axes.unicode_minus"] = False
BLUE, ORANGE, RED, GRAY = "#4C72B0", "#DD8452", "#C44E52", "#8C8C8C"


def save(fig, name):
    fig.tight_layout()
    fig.savefig(FIG / name, dpi=150)
    plt.close(fig)
    print(f"→ 輸出 outputs/figures/{name}")


# %% 圖 1：全系統每日總運量
daily = A.daily_total(S, E)
daily["萬"] = daily["trips"] / 1e4
daily["7日平均"] = daily["萬"].rolling(7, center=True, min_periods=4).mean()
national = daily[daily["is_holiday"] & ~daily["is_weekend"]]     # 平日放假＝國定假日、補假
makeup = daily[~daily["is_holiday"] & daily["is_weekend"]]       # 週末上班＝補班日

MULTI_YEAR = (daily["date"].iloc[-1] - daily["date"].iloc[0]).days > 400

# 長期間（多年）：每天的點太密，改畫「工作日／放假日各自的 28 日平均」看趨勢，並標出重大事件
if MULTI_YEAR:
    # 長條陰影＝事件期間；虛線＝資料口徑改變
    EVENTS = [
        ("2021-05-19", "2021-07-26", "COVID 三級警戒"),
        ("2022-04-15", "2022-06-30", "Omicron 本土疫情"),
    ]
    BREAK = ("2023-05-23", "環狀線出站不再納入\n（約少 4.6 萬／日）")
    fig, ax = plt.subplots(figsize=(14, 5.5))
    ax.plot(daily["date"], daily["萬"], color="#B0B0B0", lw=0.4, label="每日總人次")
    for flag, name, color in [(False, "工作日", BLUE), (True, "放假日", ORANGE)]:
        s = daily[daily["is_holiday"] == flag].set_index("date")["萬"]
        ax.plot(s.index, s.rolling("28D", min_periods=5).mean(), color=color, lw=1.8, label=f"{name}（28 日平均）")
    for a, b, name in EVENTS:
        ax.axvspan(pd.Timestamp(a), pd.Timestamp(b), color=RED, alpha=0.12)
        ax.text(pd.Timestamp(a), daily["萬"].max() * 1.05, name, fontsize=8.5, color=RED)
    ax.axvline(pd.Timestamp(BREAK[0]), color=GRAY, ls="--", lw=1)
    ax.text(pd.Timestamp(BREAK[0]), 18, " " + BREAK[1], fontsize=8, color=GRAY, va="bottom")
    low = daily.loc[daily["trips"].idxmin()]
    top = daily.loc[daily["trips"].idxmax()]
    ax.annotate(f"最低 {low['date']:%Y-%m-%d}\n{low['萬']:.0f} 萬", (low["date"], low["萬"]), xytext=(40, -5),
                textcoords="offset points", fontsize=8, color=RED, arrowprops=dict(arrowstyle="-", color=RED, lw=0.6))
    nye = "（跨年夜）" if (top["date"].month, top["date"].day) == (12, 31) else ""
    ax.annotate(f"最高 {top['date']:%Y-%m-%d}{nye} {top['萬']:.0f} 萬", (top["date"], top["萬"]), xytext=(-10, 4),
                textcoords="offset points", ha="right", fontsize=8)
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.set_xlim(daily["date"].iloc[0], daily["date"].iloc[-1])
    ax.set_ylabel("每日總人次（萬）")
    ax.set_ylim(0, daily["萬"].max() * 1.12)
    ax.set_title(f"全系統每日總運量（{PERIOD}）")
    ax.grid(alpha=0.3)
    ax.legend(loc="lower left", fontsize=9, ncol=3)
    save(fig, "02a_daily_total.png")

# 單一年度：畫每天的值，標出國定假日、補班日與最低的幾天
else:
    fig, ax = plt.subplots(figsize=(14, 5.5))
    ax.plot(daily["date"], daily["萬"], color=BLUE, lw=0.8, alpha=0.6, label="每日總人次")
    ax.plot(daily["date"], daily["7日平均"], color="black", lw=1.6, label="7 日移動平均")
    ax.scatter(national["date"], national["萬"], color=RED, s=22, zorder=3, label="平日放假（國定假日、補假）")
    ax.scatter(makeup["date"], makeup["萬"], color="#55A868", marker="^", s=35, zorder=3, label="週六補班")
    # 標註最低的幾天：彼此至少相隔 10 天，避免同一個連假擠滿標籤
    lows = []
    for _, r in daily.sort_values("trips").iterrows():
        if all(abs((r["date"] - d).days) >= 10 for d in lows):
            lows.append(r["date"])
            label = r["note"] or ("週日" if r["weekday"] == 7 else "")
            ax.annotate(f"{r['date']:%m/%d} {label}\n{r['萬']:.0f} 萬", (r["date"], r["萬"]), xytext=(0, -30),
                        textcoords="offset points", ha="center", fontsize=8, color=RED,
                        arrowprops=dict(arrowstyle="-", color=RED, lw=0.6))
        if len(lows) == 4:
            break
    first = daily.iloc[0]
    if first["date"].month == 1 and first["date"].day == 1:
        ax.annotate("元旦：凌晨時段在前一年 12 月的檔案\n（該月未載入，數字偏低）", (first["date"], first["萬"]),
                    xytext=(115, -25), textcoords="offset points", fontsize=7.5, color=GRAY,
                    arrowprops=dict(arrowstyle="-", color=GRAY, lw=0.6))
    top = daily.loc[daily["trips"].idxmax()]
    nye = "（跨年夜）" if (top["date"].month, top["date"].day) == (12, 31) else ""
    ax.annotate(f"{top['date']:%m/%d}{nye} 最高 {top['萬']:.0f} 萬", (top["date"], top["萬"]), xytext=(-10, 8),
                textcoords="offset points", ha="right", fontsize=8)
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    ax.set_ylabel("每日總人次（萬）")
    ax.set_ylim(0, daily["萬"].max() * 1.12)
    ax.set_title(f"全系統每日總運量（{PERIOD}）")
    ax.grid(alpha=0.3)
    ax.legend(loc="lower right", fontsize=9, ncol=2)
    save(fig, "02a_daily_total.png")

wd = daily[~daily["is_holiday"]]["萬"]
hd = daily[daily["is_holiday"]]["萬"]
print(f"[1] 共 {len(daily)} 天、總人次 {daily['trips'].sum() / 1e8:.2f} 億；工作日平均 {wd.mean():.1f} 萬、放假日平均 {hd.mean():.1f} 萬"
      f"（放假日是工作日的 {hd.mean() / wd.mean():.0%}）")
print("    最低 5 天：", [(f"{r.date:%Y-%m-%d}", r.note, round(r.萬)) for r in daily.nsmallest(5, "trips").itertuples()])
print(f"    最高：{top['date']:%Y-%m-%d} {top['note']} {top['萬']:.1f} 萬")

# %% 圖 2：工作日 vs 放假日 24 小時曲線
hp = A.hourly_profile(start=S, end=E)
piv = hp.pivot(index="hour", columns="day_type", values="avg_trips").reindex(range(24)) / 1e4  # 停駛時段為 NaN → 線會斷開
fig, ax = plt.subplots(figsize=(11, 5))
for col, color in [("工作日", BLUE), ("放假日", ORANGE)]:
    n = hp.loc[hp["day_type"] == col, "n_days"].iloc[0]
    ax.plot(piv.index, piv[col], marker="o", color=color, label=f"{col}（{n} 天平均）")
ax.axvspan(1.5, 4.5, color=GRAY, alpha=0.15)
ax.text(3, piv.max().max() * 0.5, "停駛 02～04\n（跨年等特殊日\n延長營運除外）", ha="center", color=GRAY, fontsize=9)
ax.set_xticks(range(24))
ax.set_xlabel("時段（點）")
ax.set_ylabel("平均每小時進站人次（萬）")
ax.set_title(f"工作日 vs 放假日 24 小時運量（{PERIOD}）")
ax.grid(alpha=0.3)
ax.legend()
save(fig, "02b_hourly_workday_holiday.png")
for col in ["工作日", "放假日"]:
    s = piv[col].dropna()
    print(f"[2] {col}：最高 {s.idxmax()} 時 {s.max():.1f} 萬；全日 {s.sum():.0f} 萬")
peak = piv["工作日"].loc[[7, 8]].sum() + piv["工作日"].loc[[17, 18]].sum()
print(f"    工作日 07–08 與 17–18 共 4 小時佔全日 {peak / piv['工作日'].sum():.0%}")

# %% 圖 3：進出站人次前 20 名車站
rank = A.station_ranking(S, E)
top20 = rank.head(20).iloc[::-1]
fig, ax = plt.subplots(figsize=(10, 8))
y = np.arange(len(top20))
ax.barh(y - 0.2, top20["entries_per_day"] / 1e4, height=0.4, color=BLUE, label="進站")
ax.barh(y + 0.2, top20["exits_per_day"] / 1e4, height=0.4, color=ORANGE, label="出站")
ax.set_yticks(y, top20["station"])
for yi, v in zip(y, (top20["entries_per_day"] + top20["exits_per_day"]) / 1e4):
    ax.text(max(top20["entries_per_day"].max(), top20["exits_per_day"].max()) / 1e4 * 1.02, yi, f"合計 {v:.1f}",
            va="center", fontsize=8, color=GRAY)
ax.set_xlabel("平均每日人次（萬）")
ax.set_title(f"進出站人次前 20 名車站（{PERIOD}）")
ax.set_xlim(0, top20[["entries_per_day", "exits_per_day"]].max().max() / 1e4 * 1.25)
ax.grid(axis="x", alpha=0.3)
ax.legend(loc="lower right")
save(fig, "02c_top_stations.png")
share = rank.head(20)["total"].sum() / rank["total"].sum()
print(f"[3] 第 1 名 {rank.iloc[0]['station']} 每日進出 {(rank.iloc[0]['entries_per_day'] + rank.iloc[0]['exits_per_day']) / 1e4:.1f} 萬，"
      f"是第 2 名 {rank.iloc[1]['station']} 的 {rank.iloc[0]['total'] / rank.iloc[1]['total']:.1f} 倍；前 20 站佔全系統進出 {share:.0%}（共 {len(rank)} 站）")

# %% 圖 4：前 20 大 OD 組合（不分方向）
od = A.top_od_pairs(20, S, E, undirected=True)
od["label"] = od["station_a"] + " ↔ " + od["station_b"]
od = od.iloc[::-1]
fig, ax = plt.subplots(figsize=(10, 8))
bars = ax.barh(od["label"], od["trips_per_day"] / 1e4, color=BLUE)
ax.bar_label(bars, labels=[f"{v / 1e4:.2f}" for v in od["trips_per_day"]], padding=3, fontsize=8)
ax.set_xlabel("平均每日人次（萬，兩個方向合計）")
ax.set_title(f"前 20 大 OD 組合：哪兩站之間最多人搭（{PERIOD}，不含同站進出）")
ax.set_xlim(0, od["trips_per_day"].max() / 1e4 * 1.15)
ax.grid(axis="x", alpha=0.3)
save(fig, "02d_top_od_pairs.png")
od_desc = od.iloc[::-1]
n_tpe = (od_desc[["station_a", "station_b"]] == "台北車站").any(axis=1).sum()
print(f"[4] 第 1 名 {od_desc.iloc[0]['label']} 每日 {od_desc.iloc[0]['trips_per_day']:.0f} 人次；前 20 名中有 {n_tpe} 組包含台北車站")
print("    前 5：", od_desc.head(5)[["label", "trips_per_day"]].round(0).values.tolist())

# %% 圖 5：星期 × 時段熱力圖
m = A.weekday_hour_matrix(S, E) / 1e4
m.loc[:, [2, 3, 4]] = np.nan  # 停駛時段：只有跨年等特殊日有零星資料，熱力圖一律留白
fig, ax = plt.subplots(figsize=(14, 4.8))
im = ax.imshow(m.values, aspect="auto", cmap="YlOrRd")
ax.set_xticks(range(24), [f"{h:02d}" for h in range(24)])
ax.set_yticks(range(7), m.index)
for i in range(m.shape[0]):
    for j in range(m.shape[1]):
        v = m.iat[i, j]
        if pd.notna(v) and v >= 1:
            ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=7,
                    color="white" if v > np.nanmax(m.values) * 0.6 else "black")
ax.set_xlabel("時段（點）；02～04 停駛為空白")
ax.set_title(f"星期 × 時段 平均每小時進站人次（萬，{PERIOD}）")
fig.colorbar(im, ax=ax, label="萬人次", fraction=0.025, pad=0.01)
save(fig, "02e_weekday_hour_heatmap.png")
mx = m.stack().idxmax()
print(f"[5] 最熱：{mx[0]} {mx[1]:02d} 時 {m.loc[mx]:.1f} 萬；週六 18 時 {m.loc['週六', 18]:.1f} 萬、週日 08 時 {m.loc['週日', 8]:.1f} 萬；"
      f"週五 22 時 {m.loc['週五', 22]:.1f} 萬 vs 週一 22 時 {m.loc['週一', 22]:.1f} 萬")

# %% 圖 6：早上 / 傍晚進站比（住宅區 vs 辦公區）
ratio = A.am_pm_ratio(S, E)
st = pd.read_csv(ROOT / "data" / "processed" / "stations.csv")
rm = ratio.merge(st, left_on="station", right_on="station_name", how="left")
assert rm["lat"].notna().all(), rm[rm["lat"].isna()]

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(16, 9), gridspec_kw={"width_ratios": [1.1, 1]})
lim = np.nanmax(np.abs(rm["log2_ratio"]))
norm = TwoSlopeNorm(vcenter=0, vmin=-lim, vmax=lim)
size = (rm["am_entries"] + rm["pm_entries"]) / (rm["am_entries"] + rm["pm_entries"]).max() * 400 + 15
sc = ax1.scatter(rm["lon"], rm["lat"], c=rm["log2_ratio"], cmap="RdBu_r", norm=norm, s=size,
                 edgecolors="black", linewidths=0.4)
for _, r in pd.concat([rm.head(6), rm.tail(6)]).iterrows():
    ax1.annotate(r["station"], (r["lon"], r["lat"]), xytext=(4, 3), textcoords="offset points", fontsize=8)
ax1.set_aspect(1 / np.cos(np.radians(25.05)))
cb = fig.colorbar(sc, ax=ax1, fraction=0.04, pad=0.02)
ticks = [-3, -2, -1, 0, 1, 2]
cb.set_ticks([t for t in ticks if -lim <= t <= lim])
cb.set_ticklabels([f"{2 ** t:g}" for t in ticks if -lim <= t <= lim])
cb.set_label("早上進站 ÷ 傍晚進站（對數刻度）")
ax1.set_title("紅＝早上進站多（偏住宅區）　藍＝傍晚進站多（偏辦公區）\n圓圈大小＝早晚進站量")
ax1.set_xlabel("經度")
ax1.set_ylabel("緯度")
ax1.grid(alpha=0.2)

k = 12
both = pd.concat([rm.head(k), rm.tail(k)]).iloc[::-1]
colors = [RED if v > 1 else BLUE for v in both["ratio"]]
# 長條從 1 開始往右（>1）或往左（<1）延伸，對數刻度下長度才代表倍數
ax2.barh(both["station"], np.abs(both["ratio"] - 1), left=np.minimum(both["ratio"], 1), color=colors)
ax2.set_xscale("log", base=2)
ax2.axvline(1, color="black", lw=0.8)
ax2.set_xticks([1 / 8, 1 / 4, 1 / 2, 1, 2, 4, 8], ["1/8", "1/4", "1/2", "1", "2", "4", "8"])
for yi, v in enumerate(both["ratio"]):
    if v > 1:  # 紅色長條：數字放在長條右端外側
        ax2.text(v * 1.08, yi, f"{v:.2f}", va="center", ha="left", fontsize=8)
    else:      # 藍色長條：數字放在長條左端內側（白字），避免跑出圖框和站名重疊
        ax2.text(v * 1.06, yi, f"{v:.2f}", va="center", ha="left", fontsize=8, color="white")
ax2.axhline(k - 0.5, color=GRAY, ls="--", lw=0.8)
ax2.set_xlim(1 / 10, 10)
ax2.set_title(f"比例最高與最低各 {k} 站")
ax2.grid(axis="x", alpha=0.3)
fig.suptitle(f"工作日 早上(07–08 時)進站 ÷ 傍晚(17–18 時)進站（{PERIOD}）", fontsize=14)
save(fig, "02f_am_pm_ratio.png")
print(f"[6] 比例 > 1（偏住宅）{(rm['ratio'] > 1).sum()} 站、< 1（偏辦公）{(rm['ratio'] < 1).sum()} 站；"
      f"最高 {rm.iloc[0]['station']} {rm.iloc[0]['ratio']:.2f}、最低 {rm.iloc[-1]['station']} {rm.iloc[-1]['ratio']:.2f}")
print("    最高 8：", rm.head(8)[["station", "ratio"]].round(2).values.tolist())
print("    最低 8：", rm.tail(8)[["station", "ratio"]].round(2).values.tolist())
