# %% [markdown]
# # 01 資料初探：單月 OD 資料
# 目標：搞清楚欄位、資料量、怪資料，並估算全部月份能不能用 pandas 一次讀完。
# 在 VS Code 可用 Shift+Enter 逐段執行；也可整支執行：
#   .venv\Scripts\python.exe analysis/01_explore.py

# %% 設定
import sys
import time
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).absolute().parent.parent if "__file__" in globals() else Path.cwd()
sys.path.insert(0, str(ROOT / "src"))

YM = "202609"  # 要檢查的月份
CSV = ROOT / "data" / "raw" / f"od_{YM}.csv"
FIG_DIR = ROOT / "outputs" / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)
RAM_GB = 32  # 本機 RAM（Win32_ComputerSystem 查到 31.4 GB）

plt.rcParams["font.family"] = ["Microsoft JhengHei", "sans-serif"]  # 讓圖表能顯示中文
plt.rcParams["axes.unicode_minus"] = False
pd.set_option("display.width", 120)

print(f"檔案：{CSV.name}，{CSV.stat().st_size / 1024**2:.1f} MB")

# %% 1. 偵測編碼
# 讀前 1 MB 的位元組，依序嘗試各種編碼；utf-8-sig 代表開頭有 BOM（EF BB BF）
with open(CSV, "rb") as f:
    head = f.read(1024 * 1024)
head = head[: head.rfind(b"\n") + 1]  # 切在換行處，避免把一個中文字切成兩半

has_bom = head.startswith(b"\xef\xbb\xbf")
for enc in ["utf-8-sig", "utf-8", "big5"]:
    try:
        head.decode(enc)
        print(f"可用 {enc} 解碼")
        break
    except UnicodeDecodeError:
        print(f"{enc} 解碼失敗")
ENCODING = "utf-8-sig" if has_bom else enc
print(f"→ 開頭有 BOM：{has_bom}，採用編碼：{ENCODING}")
print("換行符號：", "CRLF" if b"\r\n" in head else "LF")
print("前 3 行：")
for line in head.decode(ENCODING).splitlines()[:3]:
    print("  ", line)

# %% 讀入整個月份（先全部當字串讀，避免 pandas 自作主張把 "00" 轉成 0）
t0 = time.time()
df_raw = pd.read_csv(CSV, encoding=ENCODING, dtype=str, engine="pyarrow")
print(f"讀取耗時 {time.time() - t0:.1f} 秒，{len(df_raw):,} 列 × {df_raw.shape[1]} 欄")

# %% 欄位名稱、型態、缺值
print("欄位：", list(df_raw.columns))
print("\n缺值數：")
print(df_raw.isna().sum())
print("\n空字串數：")
print((df_raw == "").sum())

# 轉成正確型態
df = df_raw.assign(
    日期=pd.to_datetime(df_raw["日期"], format="%Y-%m-%d"),
    時段=df_raw["時段"].astype("int8"),
    人次=pd.to_numeric(df_raw["人次"]).astype("int32"),
)
print("\n轉換後型態：")
print(df.dtypes)

# %% 2. 基本統計
n_days = df["日期"].nunique()
hours = sorted(int(h) for h in df["時段"].unique())
stations_in = set(df["進站"].unique())
stations_out = set(df["出站"].unique())
print(f"總筆數：{len(df):,}")
print(f"日期：{df['日期'].min().date()} ～ {df['日期'].max().date()}（{n_days} 天）")
print(f"時段：{hours}（共 {len(hours)} 個；02～04 時沒有資料＝停駛）")
print(f"進站數 {len(stations_in)}、出站數 {len(stations_out)}、兩者相同：{stations_in == stations_out}")
print(f"總人次：{df['人次'].sum():,}，日均 {df['人次'].sum() / n_days / 1e4:.1f} 萬")

# 每天每時段的列數是否固定
per_slot = df.groupby(["日期", "時段"]).size()
print(f"\n每個（日期, 時段）的列數：{per_slot.value_counts().to_dict()}")

# %% 為什麼每個時段不是 站數×站數 列？
# 進站與出站的站名清單不一樣，先看差在哪
pairs = df[["進站", "出站"]].drop_duplicates()
print(f"出現過的 OD 組合：{len(pairs):,}（進站數 × 出站數 = {len(stations_in) * len(stations_out):,}）")
print("每個進站對應的出站數分布：", pairs.groupby("進站").size().value_counts().to_dict())
print("只出現在「進站」的名稱：", sorted(stations_in - stations_out))
print("只出現在「出站」的名稱：", sorted(stations_out - stations_in))

# 同一個地名有好幾種寫法的（去掉開頭的路線英文代號、結尾的「站」後相同）
base = lambda s: pd.Series(sorted(s)).str.replace(r"^[A-Z]+", "", regex=True).str.removesuffix("站")
all_names = pd.Series(sorted(stations_in | stations_out))
groups = all_names.groupby(base(stations_in | stations_out).values).agg(list)
print("同一地名的多種寫法：")
for k, v in groups[groups.str.len() > 1].items():
    print(f"  {k}：{v}  進站有 {[n for n in v if n in stations_in]}，出站有 {[n for n in v if n in stations_out]}")

# %% 人次分布
print("人次描述統計：")
print(df["人次"].describe(percentiles=[0.5, 0.75, 0.9, 0.99, 0.999]).round(1))
zero_ratio = (df["人次"] == 0).mean()
print(f"人次 = 0 的列佔 {zero_ratio:.1%}")

print("\n單筆人次最大的 10 列：")
print(df.nlargest(10, "人次").to_string(index=False))

# %% 圖 1：每小時平均人次（平日 vs 假日）
df["假日"] = df["日期"].dt.day_of_week >= 5  # 先只用週六日判斷，國定假日之後再處理
hourly = (
    df.groupby(["假日", "日期", "時段"])["人次"].sum()
    .groupby(["假日", "時段"]).mean().unstack(0) / 1e4
)
fig, ax = plt.subplots(figsize=(10, 5))
ax.plot(hourly.index, hourly[False], marker="o", label="平日（週一～五）")
ax.plot(hourly.index, hourly[True], marker="o", label="週末（週六、日）")
ax.set_xticks(range(0, 24))
ax.set_xlabel("時段（點）")
ax.set_ylabel("平均每小時人次（萬）")
ax.set_title(f"{YM[:4]}-{YM[4:]} 每小時平均人次：平日 vs 週末")
ax.grid(alpha=0.3)
ax.legend()
fig.tight_layout()
fig.savefig(FIG_DIR / "01_hourly_profile.png", dpi=150)
plt.close(fig)

# %% 圖 2：單筆人次分布（對數刻度，因為極度右偏）
fig, ax = plt.subplots(figsize=(10, 5))
bins = np.logspace(0, np.log10(df["人次"].max() + 1), 60)
ax.hist(df.loc[df["人次"] > 0, "人次"], bins=bins, color="#4C72B0")
ax.set_xscale("log")
ax.set_yscale("log")
ax.set_xlabel("單筆人次（對數刻度）")
ax.set_ylabel("列數（對數刻度）")
ax.set_title(f"{YM[:4]}-{YM[4:]} 單筆（日×時×OD）人次分布，不含 0（0 佔 {zero_ratio:.0%}）")
ax.grid(alpha=0.3)
fig.tight_layout()
fig.savefig(FIG_DIR / "01_count_distribution.png", dpi=150)
plt.close(fig)

# %% 圖 3：每日總人次
daily = df.groupby("日期")["人次"].sum() / 1e4
fig, ax = plt.subplots(figsize=(10, 4.5))
colors = ["#DD8452" if d.day_of_week >= 5 else "#4C72B0" for d in daily.index]
ax.bar(daily.index.day, daily.values, color=colors)
ax.set_xlabel("日")
ax.set_ylabel("總人次（萬）")
ax.set_title(f"{YM[:4]}-{YM[4:]} 每日總人次（橘色＝週末）")
ax.set_xticks(daily.index.day)
ax.grid(axis="y", alpha=0.3)
fig.tight_layout()
fig.savefig(FIG_DIR / "01_daily_total.png", dpi=150)
plt.close(fig)
print("每日總人次（萬）：最高", daily.idxmax().date(), f"{daily.max():.1f}",
      "／最低", daily.idxmin().date(), f"{daily.min():.1f}")

# %% 3. 怪資料檢查
checks = {
    "人次 < 0": (df["人次"] < 0).sum(),
    "人次 = 0": (df["人次"] == 0).sum(),
    "進出同一站": (df["進站"] == df["出站"]).sum(),
    "進出同一站且人次 > 0": ((df["進站"] == df["出站"]) & (df["人次"] > 0)).sum(),
    "完全重複的列": df_raw.duplicated().sum(),
    "（日期,時段,進站,出站）重複": df_raw.duplicated(["日期", "時段", "進站", "出站"]).sum(),
}
for k, v in checks.items():
    print(f"{k:<24}{v:>12,}  ({v / len(df):.2%})")

same = df[df["進站"] == df["出站"]]
print(f"\n進出同一站的總人次：{same['人次'].sum():,}（佔全部 {same['人次'].sum() / df['人次'].sum():.2%}）")
print("同站進出人次最多的 5 站：")
print(same.groupby("進站")["人次"].sum().nlargest(5))

# %% 站名檢查：前後空白、台／臺混用、其他特殊字元
names = pd.Series(sorted(stations_in | stations_out))
print(f"站名共 {len(names)} 個")
print("前後有空白：", names[names != names.str.strip()].tolist())
print("含全形空白：", names[names.str.contains("　")].tolist())
tai1 = names[names.str.contains("台")].tolist()
tai2 = names[names.str.contains("臺")].tolist()
print("含「台」：", tai1)
print("含「臺」：", tai2)
# 把「臺」統一成「台」後如果有站名撞在一起，就代表同一站有兩種寫法
norm = names.str.replace("臺", "台")
dup = norm[norm.duplicated(keep=False)]
print("台／臺 統一後撞名：", names[dup.index].tolist() or "無")
print("含非中文字元的站名：", names[~names.str.fullmatch(r"[一-鿿]+")].tolist())
print("\n全部站名：")
print("、".join(names))

# %% 4. 估算全部月份的資料量與記憶體
import download  # src/download.py

rows = download.load_index()
total_bytes = 0
for r in rows:
    total_bytes += int(download.request_with_retry("HEAD", r["url"]).headers["Content-Length"])
bytes_per_row = CSV.stat().st_size / len(df)
est_rows = total_bytes / bytes_per_row
print(f"全部 {len(rows)} 個月 CSV 合計 {total_bytes / 1024**3:.1f} GB")
print(f"本月每列約 {bytes_per_row:.1f} bytes → 估計總列數 {est_rows / 1e8:.1f} 億列")

# 不同讀法下 pandas 每列佔多少記憶體
mem_str = df_raw.memory_usage(deep=True).sum() / len(df_raw)  # 全部是字串（object）
df_cat = df.drop(columns="假日").astype({"進站": "category", "出站": "category"})
mem_cat = df_cat.memory_usage(deep=True).sum() / len(df_cat)  # 站名用 category、數字用小整數
print(f"\npandas 每列記憶體：全字串 {mem_str:.0f} B；優化型態（category + int8/int32）{mem_cat:.1f} B")
for label, b in [("全字串", mem_str), ("優化型態", mem_cat)]:
    gb = est_rows * b / 1024**3
    print(f"  全部月份用「{label}」讀入約需 {gb:,.0f} GB（RAM {RAM_GB} GB，安全上限 {RAM_GB // 2} GB）")
print("※ pandas 做 groupby / merge 時常需要資料量 2～3 倍的暫存記憶體，所以以 RAM 的一半當安全上限")
print("結論：就算優化型態也只是勉強塞得下，一做運算就會爆，而且 read_csv 讀的當下仍是字串；")
print("      → 不用 pandas 一次讀完。改成每月轉成 Parquet，再用 DuckDB 以 SQL 直接查詢（不必全部載入記憶體），")
print("        聚合後的小結果再交給 pandas 畫圖。")
