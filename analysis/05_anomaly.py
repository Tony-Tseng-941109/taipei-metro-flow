# %% [markdown]
# # 05 異常偵測：哪些「站 × 小時」的人次明顯偏離平常？
# 1. 基準（正常值）：同站、同方向（進／出）、同星期幾、同時段，「過去 8 週」的中位數，只用「正常日」
#    正常日 = 平日且不放假，或週末且放假（排除國定假日、補假、週六補班這些「日曆特殊日」）
# 2. 殘差 = 實際 − 基準；穩健 z = 殘差 ÷ (1.4826 × MAD)，MAD 依「站 × 方向 × 時段 × 平日/週末」計算
# 3. |z| > 3 且 |殘差| ≥ 30 人 → 異常格；同一天、同方向（增/減）、相鄰時段（±1 小時）、附近車站（≤ 1.5 km）合併成事件
# 4. 對照「臺北捷運廣場各場地活動」（src/plaza_events.py）
# 5. 驗證：跨年夜、颱風假（臺北市政府人事處「歷次天然災害停班停課訊息」）
# 7. LightGBM：時段、星期、假日、天氣 → 人次，與中位數基準比較 MAE（--no-lgbm 可略過）
# 資料：app/data/station_hour_daily.parquet（每站每時每天的進出站，src/precompute.py 產生）
# 執行：.venv\Scripts\python.exe analysis/05_anomaly.py

# %% 設定
import argparse
import sys
from pathlib import Path

import duckdb
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

ROOT = Path(__file__).absolute().parent.parent if "__file__" in globals() else Path.cwd()
sys.path.insert(0, str(ROOT / "src"))
from stations import LINES  # noqa: E402
APP_DATA = ROOT / "app" / "data"
PROC = ROOT / "data" / "processed"
FIG = ROOT / "outputs" / "figures"
FIG.mkdir(parents=True, exist_ok=True)
plt.rcParams["font.family"] = ["Microsoft JhengHei", "sans-serif"]
plt.rcParams["axes.unicode_minus"] = False
BLUE, ORANGE, RED, GRAY = "#4C72B0", "#DD8452", "#C44E52", "#8C8C8C"

parser = argparse.ArgumentParser()
parser.add_argument("--no-lgbm", action="store_true", help="略過第 7 部分（LightGBM）")
args, _ = parser.parse_known_args()

WEEKS = 8               # 基準用過去幾週
MIN_BASE_OBS = 4        # 過去 8 週至少要有幾個正常日才算基準
Z_TH = 3.0
MIN_ABS = 30            # 殘差至少幾人才算異常（避免小站深夜 2 → 10 人也被標出來）
NEAR_KM = 1.5           # 「附近車站」的距離
SYSTEM_N = 40           # 事件涉及 ≥ 40 站 → 視為全系統事件
RING_BREAK = "2023-05-23"
CHECK_HOURS = [h for h in range(24) if h not in (2, 3, 4)]   # 02～04 停駛
TYPHOON = {  # 臺北市全天停止上班上課（資料期間內）：臺北市政府人事處公告；利奇馬見 2019-08-08 新聞（人事處列表只列 8/8 晚上）
    "2019-08-09": "利奇馬颱風", "2019-09-30": "米塔颱風", "2023-08-03": "卡努颱風", "2024-07-24": "凱米颱風", "2024-07-25": "凱米颱風",
    "2024-10-02": "山陀兒颱風", "2024-10-03": "山陀兒颱風", "2024-10-31": "康芮颱風",
    "2026-07-10": "巴威颱風", "2026-07-11": "巴威颱風",
}
TYPHOON_PARTIAL = {"2018-07-10": "瑪莉亞颱風（16 時起停班停課）"}


def save(fig, name):
    fig.tight_layout()
    fig.savefig(FIG / name, dpi=150)
    plt.close(fig)
    print(f"→ 輸出 outputs/figures/{name}")


# %% 1. 基準：過去 8 週同星期同時段的中位數（DuckDB 視窗函數）
con = duckdb.connect()
con.execute(f"CREATE VIEW daily AS SELECT * FROM read_parquet('{(APP_DATA / 'station_hour_daily.parquet').as_posix()}')")
con.execute(f"CREATE VIEW hol AS SELECT CAST(date AS DATE) AS date, is_holiday, note FROM read_csv_auto('{(PROC / 'holidays.csv').as_posix()}')")
# 純環狀線站：2025 年整年沒有出站（2023-05-23 起不納入）→ 斷點後的出站不分析
ring = con.execute("""
    SELECT station FROM daily WHERE year(date) = 2025 GROUP BY station HAVING SUM(exits) = 0
""").df()["station"].astype(str).tolist()
con.register("ring", pd.DataFrame({"station": ring}))
print(f"純環狀線站（{RING_BREAK} 後出站不分析）：{'、'.join(ring)}")

hours_sql = ",".join(map(str, CHECK_HOURS))
df = con.execute(f"""
    WITH long AS (
        SELECT CAST(date AS DATE) AS date, hour, CAST(station AS VARCHAR) AS station, 'entries' AS dir, entries AS v FROM daily
        UNION ALL
        SELECT CAST(date AS DATE), hour, CAST(station AS VARCHAR), 'exits', exits FROM daily
    ), j AS (
        SELECT l.*, isodow(l.date) AS wd, h.is_holiday, COALESCE(h.note, '') AS note,
               (isodow(l.date) <= 5 AND NOT h.is_holiday) OR (isodow(l.date) >= 6 AND h.is_holiday) AS normal
        FROM long l JOIN hol h USING (date)
        WHERE l.hour IN ({hours_sql})
          AND NOT (l.dir = 'exits' AND l.date >= DATE '{RING_BREAK}' AND l.station IN (SELECT station FROM ring))
    )
    SELECT *,
        median(CASE WHEN normal THEN v END) OVER w AS base,
        count(CASE WHEN normal THEN v END) OVER w AS n_base
    FROM j
    WINDOW w AS (PARTITION BY station, dir, wd, hour ORDER BY date
                 RANGE BETWEEN INTERVAL {WEEKS * 7} DAYS PRECEDING AND INTERVAL 1 DAYS PRECEDING)
""").df()
df["date"] = pd.to_datetime(df["date"])
# 營運時段：00、01 時記在「前一個營運日」（例：12/31 的 00 時 = 1/1 凌晨 0 點，跨年人潮在這裡）
# → 排序與「相鄰時段」用 sh：05…23 → 5…23，00、01 → 24、25
df["sh"] = np.where(df["hour"] < 5, df["hour"] + 24, df["hour"]).astype("int8")
df = df[df["n_base"] >= MIN_BASE_OBS].copy()
print(f"有基準的格子：{len(df):,}（站 × 方向 × 時段 × 天），{df['date'].min().date()} ～ {df['date'].max().date()}")

# %% 2. 殘差與穩健 z-score（MAD）
df["resid"] = df["v"] - df["base"]
df["weekend"] = df["wd"] >= 6
key = ["station", "dir", "hour", "weekend"]
norm = df[df["normal"]]
med = norm.groupby(key)["resid"].median().rename("r_med")
mad = (norm.join(med, on=key).assign(a=lambda d: (d["resid"] - d["r_med"]).abs())
       .groupby(key)["a"].median().rename("mad"))
df = df.join(mad, on=key)
# 尺度下限：MAD 在小站可能接近 0；用 √基準（像 Poisson 計數的標準差）和 3 人當下限
df["scale"] = np.maximum.reduce([1.4826 * df["mad"].fillna(0), np.sqrt(df["base"].clip(lower=1)), np.full(len(df), 3.0)])
df["z"] = df["resid"] / df["scale"]
df["anom"] = (df["z"].abs() > Z_TH) & (df["resid"].abs() >= MIN_ABS)
df["special"] = ~df["normal"]          # 日曆特殊日：國定假日、補假、週六補班（基準本來就不適用）
nn = df[df["normal"]]
print(f"正常日異常格比例：{nn['anom'].mean():.2%}（{nn['anom'].sum():,} / {len(nn):,}）；"
      f"特殊日：{df.loc[df['special'], 'anom'].mean():.2%}")

# %% 3. 合併成事件：同一天、同正負、相鄰時段、附近車站
st = pd.read_csv(APP_DATA / "stations.csv")
names = st["station_name"].tolist()
idx = {n: i for i, n in enumerate(names)}
lat, lon = np.radians(st["lat"].to_numpy()), np.radians(st["lon"].to_numpy())
dlat, dlon = lat[:, None] - lat[None, :], lon[:, None] - lon[None, :]
km = 2 * 6371 * np.arcsin(np.sqrt(np.sin(dlat / 2) ** 2 + np.cos(lat[:, None]) * np.cos(lat[None, :]) * np.sin(dlon / 2) ** 2))
near = km <= NEAR_KM
# 同一條線上相鄰的兩站也算「附近」：否則站距 > 1.5 km 的路段（劍潭–圓山、江子翠–龍山寺）會把全系統事件切成碎片
for _, _, segs in LINES.values():
    for seg in segs:
        for a, b in zip(seg[:-1], seg[1:]):
            near[idx[a], idx[b]] = near[idx[b], idx[a]] = True

an = df[df["anom"]].copy()
an["sign"] = np.where(an["resid"] > 0, "增加", "減少")
an["sidx"] = an["station"].map(idx)
an["event_id"] = -1
next_id = 0
for (_, _), g in an.groupby(["date", "sign"], sort=True):
    s, h = g["sidx"].to_numpy(), g["sh"].to_numpy()
    adj = near[s[:, None], s[None, :]] & (np.abs(h[:, None] - h[None, :]) <= 1)
    r, c = np.nonzero(adj)
    n_comp, lab = connected_components(coo_matrix((np.ones(len(r)), (r, c)), shape=(len(g), len(g))), directed=False)
    an.loc[g.index, "event_id"] = lab + next_id
    next_id += n_comp

def top_stations(g, k=5):
    s = g.groupby("station")["resid"].sum().abs().sort_values(ascending=False)
    return "、".join(s.index[:k])

ev = an.groupby("event_id").agg(
    date=("date", "first"), sign=("sign", "first"), wd=("wd", "first"), note=("note", "first"),
    special=("special", "first"), sh_start=("sh", "min"), sh_end=("sh", "max"),
    n_cells=("z", "size"), n_stations=("station", "nunique"),
    actual=("v", "sum"), expected=("base", "sum"), excess=("resid", "sum"), max_abs_z=("z", lambda x: x.abs().max()),
    n_entries=("dir", lambda x: (x == "entries").sum()), n_exits=("dir", lambda x: (x == "exits").sum()),
)
ev["stations"] = an.groupby("event_id").apply(top_stations, include_groups=False)
ev["main_station"] = an.groupby("event_id").apply(lambda g: top_stations(g, 1), include_groups=False)
ev["hour_start"], ev["hour_end"] = ev["sh_start"] % 24, ev["sh_end"] % 24
ev["abs_excess"] = ev["excess"].abs()
ev["pct"] = ev["excess"] / ev["expected"].clip(lower=1)
ev["scope"] = np.where(ev["n_stations"] >= SYSTEM_N, "全系統", "局部")
ev = ev.sort_values("abs_excess", ascending=False).reset_index()
print(f"異常格 {len(an):,} → 事件 {len(ev):,}（全系統 {(ev['scope'] == '全系統').sum():,}、局部 {(ev['scope'] == '局部').sum():,}）")

# %% 4. 對照捷運廣場活動：事件車站 1 km 內、活動期間涵蓋事件日期
plaza = pd.read_csv(PROC / "plaza_events.csv", parse_dates=["start", "end"]).dropna(subset=["station"])
ev_st = an.groupby("event_id")["station"].unique()

def match_plaza(row):
    sts = ev_st[row["event_id"]]
    cand = {names[j] for s in sts if s in idx for j in np.nonzero(km[idx[s]] <= 1.0)[0]}
    m = plaza[(plaza["start"] <= row["date"]) & (plaza["end"] >= row["date"]) & plaza["station"].isin(cand)]
    return "；".join(f"{r.station}：{r.name}" for r in m.itertuples())[:200]

ev["plaza_events"] = ""
local_mask = ev["scope"] == "局部"
cand_rows = ev.index[local_mask][:500]
ev.loc[cand_rows, "plaza_events"] = ev.loc[cand_rows].apply(match_plaza, axis=1)

WD = "一二三四五六日"
def fmt(e):
    return (f"{e['date'].date()}（{WD[e['wd'] - 1]}{'，' + e['note'] if e['note'] else ''}）{e['hour_start']:02d}～{e['hour_end']:02d} 時 "
            f"{e['sign']} {e['abs_excess']:,.0f} 人（{e['pct']:+.0%}），{e['n_stations']} 站：{e['stations']}")

top = ev[~ev["special"]].head(50)
print("\n===== 前 50 大事件（正常日；依偏離人數排序）=====")
for i, (_, e) in enumerate(top.iterrows(), 1):
    print(f"{i:2d}. [{e['scope']}] {fmt(e)}")

top_local = ev[~ev["special"] & local_mask].head(50)
print("\n===== 前 50 大「局部」事件（< 40 站）=====")
for i, (_, e) in enumerate(top_local.iterrows(), 1):
    print(f"{i:2d}. {fmt(e)}" + (f"\n     ↳ 廣場活動：{e['plaza_events']}" if e["plaza_events"] else ""))

# 基準比例：隨機挑一個「局部事件車站 × 日期」，附近剛好有廣場活動的機率
n_hit = (top_local["plaza_events"] != "").sum()
inc = ev.loc[cand_rows]
print(f"\n前 50 大局部事件中，附近（1 km）當天有捷運廣場活動：{n_hit} 件；前 500 大局部事件：{(inc['plaza_events'] != '').mean():.1%}")
rng = np.random.default_rng(0)
dates = pd.to_datetime(df["date"].unique())
samp = pd.DataFrame({"event_id": -1, "date": rng.choice(dates, 2000),
                     "st": rng.choice([s for s in names if s in idx], 2000)})
ev_st_backup = ev_st
ev_st = pd.Series({-(i + 1): np.array([s]) for i, s in enumerate(samp["st"])})
samp["event_id"] = [-(i + 1) for i in range(len(samp))]
base_rate = (samp.apply(match_plaza, axis=1) != "").mean()
ev_st = ev_st_backup
print(f"對照組（隨機站 × 日期）附近有廣場活動的機率：{base_rate:.1%}")

# %% 5. 驗證已知事件：跨年夜、颱風假
sysday = df.groupby(["date", "dir"])[["v", "base"]].sum().reset_index()
sysday = sysday.groupby("date")[["v", "base"]].sum()
sysday["pct"] = sysday["v"] / sysday["base"] - 1

print("\n===== 颱風假（臺北市全天停止上班上課）=====")
rows = []
for d, name in {**TYPHOON, **TYPHOON_PARTIAL}.items():
    dd = pd.Timestamp(d)
    e = ev[(ev["date"] == dd) & (ev["sign"] == "減少")]
    big = e.iloc[0] if len(e) else None
    pct = sysday["pct"].get(dd, np.nan)
    rank = int((ev[(ev["scope"] == "全系統") & (ev["sign"] == "減少")]["abs_excess"] > (big["abs_excess"] if big is not None else np.inf)).sum()) + 1 if big is not None else None
    rows.append({"date": d, "name": name, "special": bool(df.loc[df["date"] == dd, "special"].any()),
                 "detected": big is not None and big["scope"] == "全系統", "sys_pct": pct,
                 "excess": big["excess"] if big is not None else 0, "n_stations": big["n_stations"] if big is not None else 0,
                 "hours": f"{big['hour_start']:02d}～{big['hour_end']:02d}" if big is not None else "", "rank_in_system_drops": rank})
typh = pd.DataFrame(rows)
print(typh.to_string(index=False))

print("\n===== 跨年夜（營運日 12/31，17 時～隔天 01 時的「增加」事件）=====")
ny_rows = []
for y in range(2017, 2026):
    for d, hs in [(pd.Timestamp(f"{y}-12-31"), (17, 25))]:
        e = ev[(ev["date"] == d) & (ev["sign"] == "增加") & (ev["sh_end"] >= hs[0]) & (ev["sh_start"] <= hs[1])]
        if len(e):
            b = e.iloc[0]
            ny_rows.append({"date": d.date(), "hours": f"{b['hour_start']:02d}～{b['hour_end']:02d}", "excess": b["excess"],
                            "pct": b["pct"], "n_stations": b["n_stations"], "stations": b["stations"],
                            "after_midnight": int(an[(an["event_id"] == b["event_id"]) & (an["sh"] >= 24)]["resid"].sum())})
        else:
            ny_rows.append({"date": d.date(), "hours": "", "excess": 0, "pct": np.nan, "n_stations": 0, "stations": "（未偵測到）"})
ny = pd.DataFrame(ny_rows)
print(ny.to_string(index=False))

# %% 圖：全系統每日偏離 % ＋ 標出颱風假、跨年
fig, ax = plt.subplots(figsize=(13, 4.5))
nd = sysday[sysday.index.isin(df.loc[df["normal"], "date"].unique())]
ax.plot(nd.index, nd["pct"] * 100, color=GRAY, lw=0.5)
for d, name in TYPHOON.items():
    dd = pd.Timestamp(d)
    if dd in sysday.index:
        ax.scatter(dd, sysday.loc[dd, "pct"] * 100, color=BLUE, zorder=3, s=22)
ax.scatter([], [], color=BLUE, s=22, label="颱風假（臺北市全天停班停課）")
for y in range(2017, 2026):
    dd = pd.Timestamp(f"{y}-12-31")
    if dd in nd.index:  # 2021-12-31 是元旦補假（特殊日），不畫
        ax.scatter(dd, nd.loc[dd, "pct"] * 100, color=RED, zorder=3, s=22, marker="^")
ax.scatter([], [], color=RED, s=22, marker="^", label="12/31 跨年夜（正常日）")
ax.axhline(0, color="black", lw=0.6)
ax.set(title="全系統每日人次相對基準的偏離（正常日；基準＝過去 8 週同星期同時段中位數）", ylabel="偏離 %")
ax.set_ylim(-100, 100)
for x0, y0, ha, txt in [("2021-04-20", -92, "right", "三級警戒 →"), ("2021-09-20", 92, "left", "← 解封後基準（過去 8 週）落後"),
                        ("2022-06-20", -45, "left", "← Omicron")]:
    ax.annotate(txt, (pd.Timestamp(x0), y0), fontsize=8.5, color="#555", ha=ha, va="center")
ax.xaxis.set_major_locator(mdates.YearLocator())
ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
ax.legend(loc="lower left", fontsize=9)
ax.grid(alpha=.3)
save(fig, "05a_system_deviation.png")

# %% 圖：z-score 分布（為什麼用 3 當門檻）
fig, ax = plt.subplots(figsize=(7, 4))
z = nn["z"].clip(-15, 15)
ax.hist(z, bins=300, color=BLUE, log=True)
for t in (-Z_TH, Z_TH):
    ax.axvline(t, color=RED, ls="--", lw=1)
ax.set(title=f"穩健 z-score 分布（正常日，{len(nn) / 1e6:.1f} 百萬格；對數縱軸）", xlabel="z（截在 ±15）", ylabel="格數")
save(fig, "05b_z_distribution.png")

# %% 圖：三個例子的實際 vs 預期
def curve(date, station, direction):
    g = df[(df["date"] == pd.Timestamp(date)) & (df["station"] == station) & (df["dir"] == direction)].sort_values("sh")
    return g["sh"], g["v"], g["base"]

examples = []
up_local = top_local[top_local["sign"] == "增加"]
if len(up_local):
    e = up_local.iloc[0]
    d = "exits" if e["n_exits"] >= e["n_entries"] else "entries"
    examples.append((e["date"], e["main_station"], d, f"最大局部「增加」事件：{e['main_station']}"))
ty = typh[typh["detected"]]
if len(ty):
    examples.append((pd.Timestamp(ty.iloc[0]["date"]), "台北車站", "entries", f"颱風假 {ty.iloc[0]['date']} {ty.iloc[0]['name']}"))
examples.append((pd.Timestamp("2024-12-31"), "市政府", "entries", "跨年夜 2024-12-31（散場在 00～01 時）"))
fig, axes = plt.subplots(1, len(examples), figsize=(5.2 * len(examples), 3.8))
for ax, (d, s, direction, title) in zip(np.atleast_1d(axes), examples):
    h, v, b = curve(d, s, direction)
    ax.plot(h, b, color=GRAY, lw=2, ls="--", label="預期（基準）")
    ax.plot(h, v, color=RED, lw=2, label="實際")
    ax.set_title(f"{title}\n{s} {'出站' if direction == 'exits' else '進站'}（{pd.Timestamp(d).date()}）", fontsize=10)
    ax.set_xticks([6, 9, 12, 15, 18, 21, 24], ["06", "09", "12", "15", "18", "21", "00(次日)"])
    ax.set_xlabel("時段（時；營運日）")
    ax.grid(alpha=.3)
np.atleast_1d(axes)[0].set_ylabel("人次")
np.atleast_1d(axes)[0].legend(fontsize=9)
save(fig, "05c_examples.png")

# %% 6. 輸出網站用檔
pub = pd.concat([
    ev[~ev["special"]].head(300),
    ev[~ev["special"] & local_mask].head(300),
    ev[ev["date"].isin(pd.to_datetime(list(TYPHOON) + list(TYPHOON_PARTIAL)))].head(30),
    ev[ev["date"].dt.strftime("%m-%d").isin(["12-31", "01-01"]) & (ev["sign"] == "增加")].head(60),
]).drop_duplicates("event_id").sort_values("abs_excess", ascending=False)
pub_cols = ["event_id", "date", "wd", "note", "special", "sign", "scope", "hour_start", "hour_end", "sh_start", "sh_end", "n_stations",
            "n_cells", "actual", "expected", "excess", "pct", "max_abs_z", "main_station", "stations", "plaza_events"]
out = pub[pub_cols].copy()
out["date"] = out["date"].dt.date
out["label"] = ""
# 已知事件標籤只貼在「當天那個全系統事件」上（同一天的零星小事件不貼）
ds, sysw = out["date"].astype(str), out["scope"] == "全系統"
typh_all = {**TYPHOON, **TYPHOON_PARTIAL}
m_t = ds.isin(typh_all) & sysw & (out["sign"] == "減少")
out.loc[m_t, "label"] = ds[m_t].map(typh_all)
out.loc[ds.str[5:].eq("12-31") & sysw & (out["sign"] == "增加"), "label"] = "跨年"
out.to_csv(APP_DATA / "anomaly_events.csv", index=False, encoding="utf-8")

# 曲線：每個事件的前 3 站 × 進出 × 全天，加上「全系統」合計
curves = []
pub_ids = set(pub["event_id"])
an_pub = an[an["event_id"].isin(pub_ids)]
top3 = (an_pub.groupby(["event_id", "station"])["resid"].sum().abs().reset_index()
        .sort_values(["event_id", "resid"], ascending=[True, False]).groupby("event_id").head(3))
dkey = df.set_index(["date", "station"]).sort_index()
for eid, g in top3.groupby("event_id"):
    d = pub.loc[pub["event_id"] == eid, "date"].iloc[0]
    for s in g["station"]:
        x = dkey.loc[(d, s)][["hour", "sh", "dir", "v", "base", "z"]].copy()
        x["event_id"], x["station"] = eid, s
        curves.append(x)
    sysx = df[df["date"] == d].groupby(["hour", "sh", "dir"])[["v", "base"]].sum().reset_index()
    sysx["z"], sysx["event_id"], sysx["station"] = np.nan, eid, "全系統"
    curves.append(sysx)
cv = pd.concat(curves, ignore_index=True)
cv["v"], cv["base"] = cv["v"].astype("float32"), cv["base"].astype("float32")
cv["z"] = cv["z"].astype("float32")
cv["hour"] = cv["hour"].astype("int8")
cv["sh"] = cv["sh"].astype("int8")
cv.to_parquet(APP_DATA / "anomaly_curves.parquet", index=False)
print(f"→ 輸出 app/data/anomaly_events.csv（{len(out)} 件）、anomaly_curves.parquet（{len(cv):,} 列，"
      f"{(APP_DATA / 'anomaly_curves.parquet').stat().st_size / 1e6:.2f} MB）")

# %% 7.（選做）LightGBM：時段、星期、假日、天氣 → 人次；與中位數基準比 MAE
if not args.no_lgbm:
    import lightgbm as lgb

    w = pd.read_csv(PROC / "weather_hourly.csv", parse_dates=["date"])
    TRAIN = ("2023-06-01", "2024-12-31")      # 環狀線斷點後、疫情後，口徑一致
    TEST = ("2025-01-01", "2025-12-31")
    m = df[(df["date"] >= TRAIN[0]) & (df["date"] <= TEST[1])].merge(w, on=["date", "hour"], how="left")
    m["month"] = m["date"].dt.month.astype("int8")
    m["note_type"] = m["note"].replace("", "無")
    m["rain_3h"] = m.groupby(["station", "dir", "date"])["precip"].transform(lambda s: s.rolling(3, min_periods=1).sum())
    # 颱風停班停課：辦公日曆沒有這一天，但人次會掉 7～9 成；不告訴模型的話，它會把「大雨」學成「沒人搭」
    m["typhoon_off"] = m["date"].dt.strftime("%Y-%m-%d").isin(TYPHOON)
    for c in ["station", "dir", "note_type"]:
        m[c] = m[c].astype("category")
    base_feats = ["station", "dir", "hour", "wd", "is_holiday", "note_type", "month", "temp", "precip", "rain_3h", "typhoon_off"]
    tr = m[m["date"] <= TRAIN[1]]
    te = m[m["date"] >= TEST[0]]
    print(f"\nLightGBM：訓練 {len(tr):,} 格（{TRAIN[0]}～{TRAIN[1]}），測試 {len(te):,} 格（{TEST[0]}～{TEST[1]}）")
    heavy = tr["precip"] >= 2
    print(f"訓練期「時雨量 ≥ 2 mm」的格子中，落在颱風假的比例：{tr.loc[heavy, 'typhoon_off'].mean():.1%}"
          f"（全部格子只有 {tr['typhoon_off'].mean():.1%}）")
    res = {"中位數基準": te["base"].to_numpy()}
    imp = {}
    for name, feats in [("LightGBM（時段/星期/假日/天氣）", base_feats), ("LightGBM＋中位數基準當特徵", base_feats + ["base"])]:
        model = lgb.LGBMRegressor(n_estimators=600, learning_rate=0.05, num_leaves=255, min_child_samples=50,
                                  subsample=0.8, subsample_freq=1, colsample_bytree=0.9, objective="l1", verbose=-1, random_state=0)
        model.fit(tr[feats], tr["v"])
        res[name] = model.predict(te[feats])
        imp[name] = pd.Series(model.booster_.feature_importance("gain"), index=feats).sort_values(ascending=False)

    groups = {"全部": np.ones(len(te), bool), "正常日": te["normal"].to_numpy(), "特殊日（國定假日等）": te["special"].to_numpy(),
              "下雨時段（≥ 2 mm/h）": (te["precip"] >= 2).to_numpy()}
    rows = []
    for g, mask in groups.items():
        r = {"資料": g, "格數": int(mask.sum())}
        for k, pred in res.items():
            r[k] = np.abs(te["v"].to_numpy()[mask] - pred[mask]).mean()
        rows.append(r)
    mae = pd.DataFrame(rows)
    print("MAE（平均每格誤差幾人，越小越好）：")
    print(mae.round(1).to_string(index=False))
    for k, s in imp.items():
        print(f"{k} 特徵重要度（gain 前 6）：" + "、".join(f"{i} {v / s.sum():.0%}" for i, v in s.head(6).items()))
    mae.to_csv(ROOT / "outputs" / "05_lgbm_mae.csv", index=False, encoding="utf-8-sig")

    fig, ax = plt.subplots(figsize=(8.5, 4))
    x = np.arange(len(mae))
    wbar = 0.27
    for i, (k, col) in enumerate(zip(res, [GRAY, ORANGE, BLUE])):
        bars = ax.bar(x + (i - 1) * wbar, mae[k], wbar, label=k, color=col)
        ax.bar_label(bars, fmt="%.1f", fontsize=8, padding=2)
    ax.set_xticks(x, mae["資料"])
    ax.set(title=f"預測誤差比較（測試期 {TEST[0][:4]} 年，每站每時段）", ylabel="MAE（人次）")
    ax.legend(fontsize=9)
    ax.grid(alpha=.3, axis="y")
    save(fig, "05d_lgbm_mae.png")
