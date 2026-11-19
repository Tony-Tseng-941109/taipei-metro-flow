# %% [markdown]
# # 07 天氣對捷運人流的影響
# 天氣：中央氣象署 CODiS 逐時觀測（src/weather.py）；每個捷運站逐時對應「有資料的最近測站」（data/processed/weather_mrt.parquet）
# 人流：app/data/station_hour_daily.parquet（每站 × 時段 × 天的進站、出站）
#
# 控制變因的做法 ——「實際 ÷ 正常值」：
#   正常值＝同站、同方向、同星期幾、同時段，前後 4 週內「同類日子（工作日/放假日）且前 3 小時都沒下雨」的中位數
#   → 比較的是「同一站、同一個星期二早上 8 點，下雨 vs 不下雨」，季節、星期、假日、時段、長期趨勢都被抵銷
# 排除：疫情期間（2020-01-21～2022-12-31）、颱風停班停課日、國定假日／補班日（日曆特殊日）、02～04 時、
#       2023-05-23 後純環狀線站的出站
# 時間對齊：捷運「日期」是營運日，00、01 時是隔天凌晨 → 日曆時間＝日期＋時段（＋1 天，若時段 < 5）
# 執行：.venv\Scripts\python.exe analysis/07_weather.py

# %% 設定
import json
import sys
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import TwoSlopeNorm

ROOT = Path(__file__).absolute().parent.parent if "__file__" in globals() else Path.cwd()
sys.path.insert(0, str(ROOT / "src"))
from known_events import COVID, RING_BREAK, TYPHOON, TYPHOON_PARTIAL  # noqa: E402

APP_DATA = ROOT / "app" / "data"
PROC = ROOT / "data" / "processed"
FIG = ROOT / "outputs" / "figures"
FIG.mkdir(parents=True, exist_ok=True)
plt.rcParams["font.family"] = ["Microsoft JhengHei", "sans-serif"]
plt.rcParams["axes.unicode_minus"] = False
BLUE, ORANGE, GREEN, RED, GRAY = "#4C72B0", "#DD8452", "#55A868", "#C44E52", "#8C8C8C"

WINDOW_DAYS = 28          # 正常值：前後各 4 週
MIN_BASE_OBS = 4
MIN_BASE = 20             # 正常值 < 20 人的格子不算比例（小數字比例很不穩）
HOURS = [h for h in range(24) if h not in (2, 3, 4)]
# 雨量分級（時雨量 mm/h）：氣象署沒有「小雨／中雨」的時雨量標準，「大雨」是 1 小時 ≥ 40 mm（或 24 小時 ≥ 80 mm）
# → 台北一年只有幾個小時達到，無法分析；改用 WMO／美國氣象學會的時雨量分級：小雨 < 2.5、中雨 2.5～7.6、大雨 ≥ 7.6
RAIN_BINS = [("無雨", None), ("微量", None), ("小雨", (0.5, 2.5)), ("中雨", (2.5, 7.6)), ("大雨", (7.6, np.inf))]
RAIN_ORDER = [r for r, _ in RAIN_BINS]
# 氣溫分級（°C）：氣象署「寒流」＝臺北站最低溫 ≤ 10 °C；「高溫資訊」黃色燈號 ≥ 36 °C
TEMP_EDGES = [-np.inf, 12, 16, 20, 24, 28, 32, np.inf]
TEMP_LABELS = ["< 12", "12–16", "16–20", "20–24", "24–28", "28–32", "≥ 32"]


def save(fig, name):
    fig.tight_layout()
    fig.savefig(FIG / name, dpi=150, bbox_inches="tight")  # bbox：圖外的圖例也存進去
    plt.close(fig)
    print(f"→ 輸出 outputs/figures/{name}")


def rain_cat(p: pd.Series, trace: pd.Series) -> pd.Series:
    c = pd.Series("無雨", index=p.index, dtype=object)
    c[trace | ((p > 0) & (p < 0.5))] = "微量"   # 署屬站解析度 0.1 mm，0.1～0.4 也算微量
    c[(p >= 0.5) & (p < 2.5)] = "小雨"
    c[(p >= 2.5) & (p < 7.6)] = "中雨"
    c[p >= 7.6] = "大雨"
    c[p.isna()] = None
    return pd.Categorical(c, categories=RAIN_ORDER, ordered=True)


def lowess(x, y, frac=0.3, n_out=80):
    """簡易 LOWESS：每個輸出點用最近 frac 比例的資料做加權（tricube）線性迴歸。"""
    x, y = np.asarray(x, float), np.asarray(y, float)
    xs = np.linspace(np.nanpercentile(x, 1), np.nanpercentile(x, 99), n_out)
    k = max(int(frac * len(x)), 10)
    out = []
    for x0 in xs:
        d = np.abs(x - x0)
        idx = np.argpartition(d, k)[:k]
        h = d[idx].max() or 1
        w = (1 - (d[idx] / h) ** 3) ** 3
        A = np.vstack([np.ones(k), x[idx] - x0]).T * np.sqrt(w)[:, None]
        b = np.linalg.lstsq(A, y[idx] * np.sqrt(w), rcond=None)[0]
        out.append(b[0])
    return xs, np.array(out)


# %% 1. 每格的實際、正常值、天氣（DuckDB）
con = duckdb.connect()
P = lambda p: p.as_posix()  # noqa: E731
con.execute(f"CREATE VIEW daily AS SELECT * FROM read_parquet('{P(APP_DATA / 'station_hour_daily.parquet')}')")
con.execute(f"CREATE VIEW hol AS SELECT CAST(date AS DATE) AS date, is_holiday FROM read_csv_auto('{P(PROC / 'holidays.csv')}')")
con.execute(f"CREATE VIEW wm AS SELECT * FROM read_parquet('{P(PROC / 'weather_mrt.parquet')}')")
ring = con.execute("SELECT CAST(station AS VARCHAR) s FROM daily WHERE year(date) = 2025 GROUP BY 1 HAVING SUM(exits) = 0").df()["s"].tolist()
skip_days = list(TYPHOON) + list(TYPHOON_PARTIAL)
con.register("skip", pd.DataFrame({"d": pd.to_datetime(skip_days)}))
con.register("ring", pd.DataFrame({"s": ring}))

df = con.execute(f"""
    WITH w AS (   -- 前 3 小時（含本小時）累積雨量：剛下過雨也會影響出門意願
        SELECT time, CAST(station_name AS VARCHAR) AS station, precip, temp, precip_station, precip_km,
               SUM(precip) OVER (PARTITION BY station_name ORDER BY time ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS rain_3h,
               COUNT(precip) OVER (PARTITION BY station_name ORDER BY time ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS n_3h
        FROM wm
    ), trace AS (
        SELECT station_id, time, precip_trace FROM read_parquet('{P(PROC / 'weather.parquet')}')
    ), long AS (
        SELECT CAST(date AS DATE) AS date, hour, CAST(station AS VARCHAR) AS station, 'entries' AS dir, entries AS v FROM daily
        UNION ALL
        SELECT CAST(date AS DATE), hour, CAST(station AS VARCHAR), 'exits', exits FROM daily
    ), j AS (
        SELECT l.*, isodow(l.date) AS wd, h.is_holiday,
               (isodow(l.date) <= 5 AND NOT h.is_holiday) OR (isodow(l.date) >= 6 AND h.is_holiday) AS normal,
               CAST(l.date AS TIMESTAMP) + INTERVAL (l.hour + CASE WHEN l.hour < 5 THEN 24 ELSE 0 END) HOUR AS ts
        FROM long l JOIN hol h USING (date)
        WHERE l.hour IN ({','.join(map(str, HOURS))})
          AND NOT (l.date BETWEEN DATE '{COVID[0]}' AND DATE '{COVID[1]}')
          AND l.date NOT IN (SELECT CAST(d AS DATE) FROM skip)
          AND NOT (l.dir = 'exits' AND l.date >= DATE '{RING_BREAK}' AND l.station IN (SELECT s FROM ring))
    ), jw AS (
        SELECT j.*, w.precip, w.temp, w.rain_3h, w.precip_station, w.precip_km, COALESCE(t.precip_trace, FALSE) AS trace,
               (w.n_3h = 3 AND w.rain_3h = 0 AND NOT COALESCE(t.precip_trace, FALSE)) AS dry
        FROM j LEFT JOIN w ON w.station = j.station AND w.time = j.ts
        LEFT JOIN trace t ON t.station_id = w.precip_station AND t.time = j.ts
        WHERE j.normal
    )
    SELECT *,
        median(CASE WHEN dry THEN v END) OVER win AS base,
        count(CASE WHEN dry THEN v END) OVER win AS n_base
    FROM jw
    WINDOW win AS (PARTITION BY station, dir, wd, hour ORDER BY date
                   RANGE BETWEEN INTERVAL {WINDOW_DAYS} DAYS PRECEDING AND INTERVAL {WINDOW_DAYS} DAYS FOLLOWING)
""").df()
df["date"] = pd.to_datetime(df["date"])
n_all = len(df)
df = df[(df["n_base"] >= MIN_BASE_OBS) & (df["base"] >= MIN_BASE) & df["precip"].notna()].copy()
df["ratio"] = df["v"] / df["base"]
df["rain"] = rain_cat(df["precip"], df["trace"])
df["day_type"] = np.where(df["wd"] >= 6, "放假日", "工作日")
df["sh"] = np.where(df["hour"] < 5, df["hour"] + 24, df["hour"])
df["temp_bin"] = pd.cut(df["temp"], TEMP_EDGES, labels=TEMP_LABELS, right=False)
print(f"分析格子：{len(df):,}（原 {n_all:,}；排除正常值不足、正常值 < {MIN_BASE} 人、無雨量資料）")
print(f"期間：{df['date'].min().date()}～{df['date'].max().date()}（排除疫情 {COVID[0]}～{COVID[1]}、颱風假 {len(skip_days)} 天）")
print("雨量類別（每站每時段格子數）：")
print(df.groupby("rain", observed=False).size().to_string())
print(f"對應測站距離：中位數 {df['precip_km'].median():.2f} km，90% {df['precip_km'].quantile(.9):.2f} km")

ent = df[df["dir"] == "entries"]


def eff(g):
    """加權比例：Σ實際 ÷ Σ正常值（大站權重大，代表「全部旅客」平均變化）"""
    return g["v"].sum() / g["base"].sum()


# %% 2. 為什麼不能直接比平均：原始平均 vs 控制後
w = ent.groupby(["date", "hour"]).agg(v=("v", "sum"), base=("base", "sum"), precip=("precip", "mean"),
                                      day_type=("day_type", "first"), month=("date", lambda d: d.iloc[0].month))
w["rainy"] = w["precip"] >= 0.5
naive = w.groupby("rainy")["v"].mean()
ctrl = w.groupby("rainy").apply(lambda g: g["v"].sum() / g["base"].sum(), include_groups=False)
mix = pd.crosstab(w["rainy"], w["month"], normalize="index") * 100
print("\n== 直接比較 vs 控制後（全系統每小時進站）==")
print(f"直接平均：無雨 {naive[False]:,.0f}、下雨 {naive[True]:,.0f} → {naive[True] / naive[False] - 1:+.1%}")
print(f"控制後（實際÷正常值）：無雨 {ctrl[False]:.3f}、下雨 {ctrl[True]:.3f} → {ctrl[True] / ctrl[False] - 1:+.1%}")
hour_mix = w.groupby("rainy").apply(lambda g: g.index.get_level_values("hour").isin(range(7, 20)).mean(), include_groups=False)
print(f"下雨時段落在 07～19 時的比例：下雨 {hour_mix[True]:.1%}、無雨 {hour_mix[False]:.1%}；"
      f"下雨時段在 5～9 月：{mix.loc[True, [5, 6, 7, 8, 9]].sum():.0f}%，無雨 {mix.loc[False, [5, 6, 7, 8, 9]].sum():.0f}%")

# %% 3. 雨量類別的整體效應（進站、出站；工作日、放假日）
rows = []
for (d, dt), g in df.groupby(["dir", "day_type"]):
    dry = eff(g[g["dry"]])
    for r in RAIN_ORDER[1:]:
        gg = g[(g["rain"] == r)]
        if len(gg) > 100:
            rows.append({"方向": "進站" if d == "entries" else "出站", "日子": dt, "雨量": r,
                         "效應": eff(gg) / dry - 1, "格數": len(gg)})
cat = pd.DataFrame(rows)
print("\n== 雨量類別效應（相對無雨；Σ實際÷Σ正常值）==")
print(cat.pivot_table(index=["方向", "日子"], columns="雨量", values="效應").reindex(columns=RAIN_ORDER[1:]).map(lambda v: f"{v:+.1%}").to_string())

fig, ax = plt.subplots(figsize=(8, 4.2))
cc = cat[cat["方向"] == "進站"]
x = np.arange(len(RAIN_ORDER) - 1)
for i, (dt, col) in enumerate([("工作日", BLUE), ("放假日", ORANGE)]):
    s = cc[cc["日子"] == dt].set_index("雨量").reindex(RAIN_ORDER[1:])["效應"] * 100
    bars = ax.bar(x + (i - .5) * .38, s, .38, color=col, label=dt)
    ax.bar_label(bars, fmt="%+.1f%%", fontsize=8, padding=2)
ax.axhline(0, color="black", lw=.6)
ax.set_xticks(x, [f"{r}\n{'T' if r == '微量' else ''}{'' if b is None else f'{b[0]}–{b[1]:g}' if np.isfinite(b[1]) else f'≥ {b[0]}'} mm/h".replace("\nT mm/h", "\n< 0.5 mm/h")
                  for r, b in RAIN_BINS[1:]])
ax.set(title="下雨時的進站人次變化（相對同站同星期同時段的無雨正常值）", ylabel="變化 %")
ax.legend()
ax.grid(alpha=.3, axis="y")
save(fig, "07a_rain_category.png")

# %% 4. 各站對下雨的敏感度（進站，小雨以上 vs 無雨）
def station_eff(g):
    dry, rain = g[g["dry"]], g[g["precip"] >= 0.5]
    return pd.Series({"eff": eff(rain) / eff(dry) - 1 if len(rain) else np.nan, "n_rain": len(rain),
                      "base_per_h": g["base"].mean()})

sens = ent[ent["sh"].between(6, 23)].groupby("station").apply(station_eff, include_groups=False)
sens_dt = (ent[ent["sh"].between(6, 23)].groupby(["station", "day_type"]).apply(station_eff, include_groups=False)["eff"]
           .unstack().rename(columns={"工作日": "eff_workday", "放假日": "eff_holiday"}))
peak = ent[(ent["day_type"] == "工作日") & ent["hour"].isin([7, 8])].groupby("station").apply(station_eff, include_groups=False)["eff"].rename("eff_am_peak")
sens = sens.join(sens_dt).join(peak)
sens = sens[sens["n_rain"] >= 200]
cl = pd.read_csv(APP_DATA / "station_clusters.csv")[["station_name", "cluster_name"]].set_index("station_name")
sens = sens.join(cl)
st = pd.read_csv(APP_DATA / "stations.csv").set_index("station_name")
sens = sens.join(st[["lat", "lon", "lines"]])
sens = sens.sort_values("eff")
print(f"\n== 各站敏感度（{len(sens)} 站；進站、06～23 時、時雨量 ≥ 0.5 mm vs 前 3 小時無雨）==")
print(f"中位數 {sens['eff'].median():+.1%}，範圍 {sens['eff'].min():+.1%} ～ {sens['eff'].max():+.1%}")
print("下降最多 10 站：")
print(sens.head(10)[["eff", "eff_workday", "eff_holiday", "eff_am_peak", "cluster_name", "n_rain"]].to_string(float_format=lambda v: f"{v:+.3f}"))
print("上升最多（或下降最少）10 站：")
print(sens.tail(10)[::-1][["eff", "eff_workday", "eff_holiday", "eff_am_peak", "cluster_name", "n_rain"]].to_string(float_format=lambda v: f"{v:+.3f}"))
print("依車站分群：")
print(sens.groupby("cluster_name")["eff"].agg(["median", "count"]).to_string(float_format=lambda v: f"{v:+.3f}"))

# 地圖
lines = json.loads((APP_DATA / "lines.json").read_text(encoding="utf-8"))
fig, ax = plt.subplots(figsize=(10, 10.5))
for ln in lines:
    p = np.array(ln["path"])
    ax.plot(p[:, 0], p[:, 1], color=ln["color"], lw=2, alpha=.35, zorder=1)
lim = np.nanmax(np.abs(sens["eff"])) * 100
sc = ax.scatter(sens["lon"], sens["lat"], c=sens["eff"] * 100, cmap="RdBu", norm=TwoSlopeNorm(0, -lim, lim),
                s=40, edgecolor="#333", lw=.4, zorder=3)
placed = []   # 簡單避讓：附近已有標籤就往下錯開；地圖東側的標籤改放左邊
for name, r in pd.concat([sens.head(10), sens.tail(10)]).sort_values("lat", ascending=False).iterrows():
    dy = 3 - 11 * sum(abs(r["lon"] - x) < 0.03 and abs(r["lat"] - y) < 0.006 for x, y in placed)
    right = r["lon"] > 121.59
    ax.annotate(f"{name} {r['eff'] * 100:+.0f}%", (r["lon"], r["lat"]), xytext=(-6 if right else 6, dy), textcoords="offset points",
                ha="right" if right else "left", fontsize=8.5, fontweight="bold",
                color=RED if r["eff"] < sens["eff"].median() else BLUE, zorder=4,
                arrowprops=dict(arrowstyle="-", color="#999", lw=.5) if dy < 0 else None)
    placed.append((r["lon"], r["lat"]))
nos = st.index.difference(sens.index)
ax.scatter(st.loc[nos, "lon"], st.loc[nos, "lat"], s=14, color="#bbb", zorder=2)
cb = fig.colorbar(sc, ax=ax, shrink=.6, pad=.02)
cb.set_label("下雨時進站變化 %（相對無雨正常值）")
ax.set(title="各站對下雨的敏感度（進站，06～23 時，時雨量 ≥ 0.5 mm）\n標示：下降最多 10 站（紅字）、最少／上升 10 站（藍字）；灰點＝資料不足",
       xlabel="經度", ylabel="緯度")
ax.set_aspect(1 / np.cos(np.radians(25.05)))
save(fig, "07b_station_sensitivity_map.png")

# %% 5. 時段差異：上班尖峰下雨 vs 假日下午下雨
SLOTS = [("工作日 早尖峰 07–09", "工作日", range(7, 10)), ("工作日 白天 10–16", "工作日", range(10, 17)),
         ("工作日 晚尖峰 17–19", "工作日", range(17, 20)), ("工作日 晚上 20–23", "工作日", range(20, 24)),
         ("放假日 上午 06–12", "放假日", range(6, 13)), ("放假日 下午 13–18", "放假日", range(13, 19)),
         ("放假日 晚上 19–23", "放假日", range(19, 24))]
rows = []
for name, dt, hrs in SLOTS:
    g = ent[(ent["day_type"] == dt) & ent["hour"].isin(hrs)]
    dry = eff(g[g["dry"]])
    for r in ["小雨", "中雨", "大雨"]:
        gg = g[g["rain"] == r]
        rows.append({"時段": name, "雨量": r, "效應": eff(gg) / dry - 1 if len(gg) > 50 else np.nan, "格數": len(gg)})
slot = pd.DataFrame(rows)
print("\n== 時段 × 雨量（進站變化）==")
print(slot.pivot(index="時段", columns="雨量", values="效應").reindex([s[0] for s in SLOTS])[["小雨", "中雨", "大雨"]]
      .map(lambda v: f"{v:+.1%}").to_string())
# 早尖峰的出站（到辦公區）也看一下：通勤族下雨照樣上班
g = df[(df["dir"] == "exits") & (df["day_type"] == "工作日") & df["hour"].isin(range(7, 10))]
print(f"工作日早尖峰「出站」中雨以上：{eff(g[g['precip'] >= 2.5]) / eff(g[g['dry']]) - 1:+.1%}")

fig, ax = plt.subplots(figsize=(9, 4.5))
piv = slot.pivot(index="時段", columns="雨量", values="效應").reindex([s[0] for s in SLOTS])[["小雨", "中雨", "大雨"]] * 100
y = np.arange(len(piv))
for i, (r, col) in enumerate(zip(piv.columns, ["#9ecae1", "#4292c6", "#08519c"])):
    bars = ax.barh(y + (i - 1) * .27, piv[r], .27, color=col, label=r)
    ax.bar_label(bars, fmt="%+.1f%%", fontsize=7.5, padding=2)
ax.axvline(0, color="black", lw=.6)
ax.set_yticks(y, piv.index)
ax.invert_yaxis()
ax.set(title="不同時段下雨的影響（進站，相對無雨正常值）", xlabel="變化 %")
ax.legend(loc="lower right", fontsize=9)
ax.grid(alpha=.3, axis="x")
save(fig, "07c_rain_by_timeslot.png")

# %% 6. 氣溫效應：每日（只用無雨時段）實際 ÷ 正常值 vs 當天平均氣溫
dd = ent[ent["dry"] & ent["sh"].between(6, 23)].groupby("date").agg(v=("v", "sum"), base=("base", "sum"),
                                                                       temp=("temp", "mean"), day_type=("day_type", "first"))
dd = dd[dd["base"] > 1e5]
dd["ratio"] = dd["v"] / dd["base"]
print("\n== 氣溫（每日，無雨時段）==")
for dt in ["工作日", "放假日"]:
    g = dd[dd["day_type"] == dt]
    tb = pd.cut(g["temp"], TEMP_EDGES, labels=TEMP_LABELS, right=False)
    print(dt, g.groupby(tb, observed=True)["ratio"].agg(["median", "size"]).T.to_string(float_format=lambda v: f"{v:.3f}"))

fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), sharey=True)
for ax, (dt, col) in zip(axes, [("工作日", BLUE), ("放假日", ORANGE)]):
    g = dd[dd["day_type"] == dt]
    ax.scatter(g["temp"], (g["ratio"] - 1) * 100, s=6, alpha=.35, color=col)
    xs, ys = lowess(g["temp"], (g["ratio"] - 1) * 100, frac=.3)
    ax.plot(xs, ys, color="black", lw=2, label="LOWESS 平滑")
    ax.axhline(0, color=GRAY, lw=.8)
    ax.axvline(12, color=BLUE, ls=":", lw=1, label="12 °C（冷氣團）")
    ax.axvline(30, color=RED, ls=":", lw=1, label="30 °C")
    ax.set(title=f"{dt}（{len(g)} 天）", xlabel="當天 06～23 時平均氣溫（°C，最近測站）")
    ax.set_ylim(-15, 15)
    ax.grid(alpha=.3)
axes[0].set_ylabel("實際 ÷ 正常值 − 1（%）")
axes[0].legend(fontsize=9)
fig.suptitle("氣溫與人流：正常值已控制季節（前後 4 週），所以這裡看的是「比同時期冷或熱」的影響；只用無雨時段", fontsize=11)
save(fig, "07d_temperature.png")

# 氣溫距平（比前後 4 週平均冷／熱幾度）：更直接回答「寒流、酷暑」
tm = dd["temp"].rolling(f"{2 * WINDOW_DAYS + 1}D", center=True, min_periods=10).mean()
dd["temp_anom"] = dd["temp"] - tm
ab = pd.cut(dd["temp_anom"], [-np.inf, -4, -2, 2, 4, np.inf], labels=["冷 4 度以上", "冷 2～4 度", "±2 度", "熱 2～4 度", "熱 4 度以上"])
print("氣溫距平（相對前後 4 週平均）：")
print(dd.groupby([ab, "day_type"], observed=True)["ratio"].agg(["median", "size"]).unstack().to_string(float_format=lambda v: f"{v:.3f}"))

# %% 7. 迴歸：log(全系統每小時進站) ~ 時段×假日 + 星期 + 假日 + 雨量 + 氣溫 （＋ 年月固定效果）
sysw = con.execute(f"""
    WITH t AS (SELECT CAST(date AS DATE) AS date, hour, SUM(entries) AS v FROM daily
               WHERE hour IN ({','.join(map(str, HOURS))}) GROUP BY 1, 2)
    SELECT t.*, h.is_holiday, isodow(t.date) AS wd,
           CAST(t.date AS TIMESTAMP) + INTERVAL (t.hour + CASE WHEN t.hour < 5 THEN 24 ELSE 0 END) HOUR AS ts
    FROM t JOIN hol h USING (date)
    WHERE NOT (t.date BETWEEN DATE '{COVID[0]}' AND DATE '{COVID[1]}') AND t.date NOT IN (SELECT CAST(d AS DATE) FROM skip)
""").df()
area = con.execute("SELECT time AS ts, AVG(precip) AS precip, AVG(temp) AS temp FROM wm GROUP BY 1").df()  # 各捷運站對應測站的平均（全市雨量）
sysw = sysw.merge(area, on="ts", how="inner").dropna(subset=["precip", "temp"])
sysw = sysw[sysw["v"] > 0]
sysw["date"] = pd.to_datetime(sysw["date"])
sysw["y"] = np.log(sysw["v"])
sysw["rain"] = pd.cut(sysw["precip"], [-1, 0.0001, 0.5, 2.5, 7.6, np.inf], labels=["無雨", "微量", "小雨", "中雨", "大雨"], right=False)
sysw["temp_bin"] = pd.cut(sysw["temp"], TEMP_EDGES, labels=TEMP_LABELS, right=False)
sysw["ym"] = sysw["date"].dt.strftime("%Y-%m")


def ols(data, terms, cluster):
    """OLS（numpy），標準誤用「依日期叢集」的穩健標準誤：同一天的各小時誤差彼此相關，不能當成獨立樣本。"""
    X = pd.get_dummies(data[terms], drop_first=True, dtype=float)
    X.insert(0, "const", 1.0)
    Xv, yv = X.to_numpy(), data["y"].to_numpy()
    XtX_inv = np.linalg.pinv(Xv.T @ Xv)
    b = XtX_inv @ Xv.T @ yv
    u = yv - Xv @ b
    g = pd.factorize(data[cluster])[0]
    S = np.zeros((Xv.shape[1], Xv.shape[1]))
    Xu = Xv * u[:, None]
    for k in np.unique(g):
        s = Xu[g == k].sum(axis=0)
        S += np.outer(s, s)
    V = XtX_inv @ S @ XtX_inv
    r2 = 1 - (u ** 2).sum() / ((yv - yv.mean()) ** 2).sum()
    return pd.DataFrame({"coef": b, "se": np.sqrt(np.diag(V))}, index=X.columns), r2


for c in ["hour", "wd"]:
    sysw[c] = sysw[c].astype(str).str.zfill(2)
sysw["hour_x_hol"] = sysw["hour"] + np.where(sysw["is_holiday"], "_假", "_平")
sysw["rain"] = sysw["rain"].astype(str)
sysw["temp_bin"] = pd.Categorical(sysw["temp_bin"].astype(str), categories=["20–24"] + [t for t in TEMP_LABELS if t != "20–24"])
sysw["rain"] = pd.Categorical(sysw["rain"], categories=["無雨", "微量", "小雨", "中雨", "大雨"])
m_naive, r2_naive = ols(sysw, ["hour_x_hol", "wd", "rain", "temp_bin"], "date")
m_fe, r2_fe = ols(sysw, ["hour_x_hol", "wd", "rain", "temp_bin", "ym"], "date")
print(f"\n== OLS：log(全系統每小時進站)，{len(sysw):,} 小時 ==")
print(f"R²：不含年月 {r2_naive:.3f}、含年月固定效果 {r2_fe:.3f}")


def pct(m, prefix):
    s = m[m.index.str.startswith(prefix)]
    return pd.DataFrame({"變化": np.exp(s["coef"]) - 1, "95% 下": np.exp(s["coef"] - 1.96 * s["se"]) - 1,
                         "95% 上": np.exp(s["coef"] + 1.96 * s["se"]) - 1})


for title, pre in [("雨量（相對無雨）", "rain_"), ("氣溫（相對 20–24 °C）", "temp_bin_")]:
    a, b = pct(m_naive, pre), pct(m_fe, pre)
    print(title)
    print(pd.concat({"不含年月": a["變化"], "含年月": b["變化"], "含年月 95% 下": b["95% 下"], "含年月 95% 上": b["95% 上"]}, axis=1)
          .map(lambda v: f"{v:+.1%}").to_string())
wdp = pct(m_fe, "wd_")
print("星期（相對週一）：" + "、".join(f"{k[-1]} {v:+.1%}" for k, v in wdp["變化"].items()))
hp = pct(m_fe, "hour_x_hol_")
hp.index = [i.replace("hour_x_hol_", "") for i in hp.index]
print("時段×假日（相對平日 00 時）：" + "、".join(f"{k} {hp.loc[k, '變化']:+.0%}" for k in ["08_平", "18_平", "13_平", "08_假", "15_假", "18_假"] if k in hp.index))

# 各因子「解釋力」：拿掉某一組變數後 R² 少多少（含年月模型）
base_terms = ["hour_x_hol", "wd", "rain", "temp_bin", "ym"]
drop_r2 = {}
for t in base_terms:
    _, r2 = ols(sysw, [x for x in base_terms if x != t], "date")
    drop_r2[t] = (r2_fe - r2, (r2_fe - r2) / (1 - r2))   # (R² 減少, 偏 R²：占「拿掉後剩下沒解釋的變異」的比例)
names = {"hour_x_hol": "時段×假日", "wd": "星期", "rain": "雨量", "temp_bin": "氣溫", "ym": "年月"}
print("拿掉該因子後 R² 減少（偏 R²）：" + "、".join(f"{names[k]} {a:.5f}（{b:.1%}）" for k, (a, b) in drop_r2.items()))

fig, axes = plt.subplots(1, 2, figsize=(12, 4.2))
for ax, (title, pre, order) in zip(axes, [("雨量（相對無雨）", "rain_", ["微量", "小雨", "中雨", "大雨"]),
                                          ("氣溫（相對 20–24 °C）", "temp_bin_", [t for t in TEMP_LABELS if t != "20–24"])]):
    for k, (m, col, lab) in enumerate([(m_naive, GRAY, "不含年月（季節沒控制）"), (m_fe, BLUE, "含年月固定效果")]):
        p = pct(m, pre)
        p.index = [i[len(pre):] for i in p.index]
        p = p.reindex(order) * 100
        yy = np.arange(len(p)) + (k - .5) * .3
        ax.errorbar(p["變化"], yy, xerr=[p["變化"] - p["95% 下"], p["95% 上"] - p["變化"]], fmt="o", color=col, label=lab, capsize=3)
    ax.axvline(0, color="black", lw=.6)
    ax.set_yticks(range(len(order)), order)
    ax.invert_yaxis()
    ax.set(title=title, xlabel="全系統每小時進站變化 %（95% 信賴區間）")
    ax.grid(alpha=.3, axis="x")
h, l = axes[0].get_legend_handles_labels()
fig.legend(h, l, loc="upper center", ncol=2, fontsize=9, bbox_to_anchor=(0.5, 0.0))
fig.suptitle(f"OLS 迴歸係數：log(人次) ~ 時段×假日 + 星期 + 雨量 + 氣溫（+ 年月）；R² {r2_naive:.3f} / {r2_fe:.3f}", fontsize=11)
save(fig, "07e_ols_coefficients.png")

# %% 7b.（選做）LightGBM：同一份全系統每小時資料，看特徵重要度
import lightgbm as lgb  # noqa: E402

L = sysw.assign(hour_i=sysw["hour"].astype(int), wd_i=sysw["wd"].astype(int), month=sysw["date"].dt.month,
                year=sysw["date"].dt.year, hol=sysw["is_holiday"].astype(int))
feats = ["hour_i", "wd_i", "hol", "precip", "temp", "month", "year"]
tr, te = L[L["date"] < "2025-01-01"], L[L["date"] >= "2025-01-01"]
gbm = lgb.LGBMRegressor(n_estimators=500, learning_rate=0.05, num_leaves=63, verbose=-1, random_state=0).fit(tr[feats], tr["y"])
mae = np.mean(np.abs(np.exp(gbm.predict(te[feats])) - te["v"]))
imp = pd.Series(gbm.booster_.feature_importance("gain"), index=feats)
imp = (imp / imp.sum()).sort_values()
fn = {"hour_i": "時段", "wd_i": "星期", "hol": "假日", "precip": "雨量", "temp": "氣溫", "month": "月份", "year": "年份"}
print(f"\nLightGBM（訓練 ～2024、測試 2025）MAE {mae:,.0f} 人／小時；特徵重要度（gain）："
      + "、".join(f"{fn[k]} {v:.1%}" for k, v in imp[::-1].items()))
# 雨量的部分依賴：其他特徵不變，只改雨量，平均預測變多少
pdp = []
for p in [0, 0.5, 1, 2.5, 5, 7.6, 15, 30]:
    X = te[feats].copy()
    X["precip"] = p
    pdp.append(np.exp(gbm.predict(X)).mean())
pdp = np.array(pdp) / pdp[0] - 1
print("LightGBM 部分依賴（雨量 0 → 0.5/1/2.5/5/7.6/15/30 mm）：" + "、".join(f"{v:+.1%}" for v in pdp[1:]))

fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
axes[0].barh([fn[k] for k in imp.index], imp * 100, color=BLUE)
for i, v in enumerate(imp * 100):
    axes[0].text(v + .5, i, f"{v:.1f}%", va="center", fontsize=8)
axes[0].set(title="LightGBM 特徵重要度（gain）", xlabel="%")
axes[1].plot([0, 0.5, 1, 2.5, 5, 7.6, 15, 30], np.r_[0, pdp[1:]] * 100, "o-", color=RED)
axes[1].axhline(0, color="black", lw=.6)
axes[1].set(title="部分依賴：只改雨量時的預測變化", xlabel="時雨量（mm/h）", ylabel="%")
axes[1].grid(alpha=.3)
save(fig, "07f_lgbm_importance.png")

# %% 8. 網站用檔
cur = (df[df["sh"].between(5, 25)].groupby(["station", "dir", "day_type", "sh"])
       .apply(lambda g: pd.Series({
           "base_mean": g["base"].mean(),
           "ratio_dry": eff(g[g["dry"]]) if g["dry"].any() else np.nan,
           "ratio_rain": eff(g[g["precip"] >= 0.5]) if (g["precip"] >= 0.5).sum() >= 10 else np.nan,
           "n_rain": int((g["precip"] >= 0.5).sum())}), include_groups=False).reset_index())
cur["hour"] = cur["sh"] % 24
cur = cur.astype({"base_mean": "float32", "ratio_dry": "float32", "ratio_rain": "float32"})
cur.to_csv(APP_DATA / "weather_station_curves.csv", index=False, encoding="utf-8", float_format="%.4f")
out = sens.reset_index().rename(columns={"index": "station_name", "station": "station_name"})
out[["station_name", "eff", "eff_workday", "eff_holiday", "eff_am_peak", "n_rain", "base_per_h", "cluster_name"]].to_csv(
    APP_DATA / "weather_sensitivity.csv", index=False, encoding="utf-8", float_format="%.4f")
slot.to_csv(APP_DATA / "weather_timeslot.csv", index=False, encoding="utf-8", float_format="%.4f")
print(f"→ 輸出 app/data/weather_station_curves.csv（{len(cur):,} 列）、weather_sensitivity.csv（{len(out)} 站）、weather_timeslot.csv")
