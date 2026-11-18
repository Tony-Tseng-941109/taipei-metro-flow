# %% [markdown]
# # TDX 官方車站資料 vs 本專案 stations.csv
# 驗證「出入口座標中位數」算出的站點位置，以及 src/stations.py 人工整理的 LINES 站序是否正確。
# 先執行 src/tdx.py 測試金鑰，再執行本檔（會先下載 TDX 資料到 data/raw/tdx/，已存在就跳過）。
# 執行：.venv\Scripts\python.exe analysis/tdx_check.py

# %% 下載 TDX 資料（北捷 TRTC、新北捷運 NTMC 的車站、站序、路線）
import json, sys, math, time
from pathlib import Path
import pandas as pd
ROOT = Path(__file__).absolute().parent.parent if "__file__" in globals() else Path.cwd()
sys.path.insert(0, str(ROOT / "src"))
from stations import LINES  # noqa: E402
from tdx import get  # noqa: E402
RAW = ROOT / "data" / "raw" / "tdx"
RAW.mkdir(parents=True, exist_ok=True)
for op in ["TRTC", "NTMC"]:
    for kind in ["Station", "StationOfLine", "Line"]:
        f = RAW / f"{kind}_{op}.json"
        if not f.exists():
            json.dump(get(f"/v2/Rail/Metro/{kind}/{op}"), open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            time.sleep(2)  # TDX 有呼叫頻率限制

# %% 座標比對
ours = pd.read_csv(ROOT / "data/processed/stations.csv").set_index("station_name")
rows = []
for op in ["TRTC", "NTMC"]:
    for s in json.load(open(RAW / f"Station_{op}.json", encoding="utf-8")):
        rows.append(dict(op=op, sid=s["StationID"], name=s["StationName"]["Zh_tw"],
                         lat=s["StationPosition"]["PositionLat"], lon=s["StationPosition"]["PositionLon"]))
t = pd.DataFrame(rows)
print("含『臺』的站名:", t[t.name.str.contains("臺")].name.tolist())
t["name_n"] = t.name.str.replace("臺", "台").str.strip()
print("TDX 有、我們沒有:", sorted(set(t.name_n) - set(ours.index)))
print("我們有、TDX 沒有:", sorted(set(ours.index) - set(t.name_n)))
# 轉乘站在 TDX 有多個代號（例如 板橋 = BL07、Y16），座標取平均
g = t.groupby("name_n").agg(lat=("lat", "mean"), lon=("lon", "mean"), ids=("sid", lambda x: "|".join(sorted(x))))
# 同一站多個代號（轉乘站）之間的距離
def km(a1, o1, a2, o2):
    return math.hypot((a1 - a2) * 111.0, (o1 - o2) * 111.0 * math.cos(math.radians(25)))
sp = []
for n, grp in t.groupby("name_n"):
    pts = grp[["lat", "lon"]].values
    sp.append((n, max((km(*p, *q) for p in pts for q in pts), default=0)))
sp = pd.Series(dict(sp))
print("轉乘站各代號座標最遠距離 > 0.1 km:", sp[sp > 0.1].round(2).sort_values(ascending=False).to_dict())
m = ours.join(g[["lat", "lon", "ids"]].add_suffix("_tdx").rename(columns={"ids_tdx": "ids"}), how="inner")
m["diff_m"] = [km(r.lat, r.lon, r.lat_tdx, r.lon_tdx) * 1000 for r in m.itertuples()]
print(f"共同 {len(m)} 站；差距中位數 {m.diff_m.median():.0f} m、90% {m.diff_m.quantile(.9):.0f} m、最大 {m.diff_m.max():.0f} m")
print(m.sort_values("diff_m", ascending=False)[["n_exits", "ids", "diff_m"]].head(10).round(0).to_string())
# 站序比對
print("\n站序比對：")
for op in ["TRTC", "NTMC"]:
    for ln in json.load(open(RAW / f"StationOfLine_{op}.json", encoding="utf-8")):
        seq = [s["StationName"]["Zh_tw"].replace("臺", "台") for s in sorted(ln["Stations"], key=lambda s: s["Sequence"])]
        lid = ln["LineID"]
        if lid not in LINES:
            print(f"  {op} {lid}（{len(seq)} 站）不在 LINES：{seq[0]}…{seq[-1]}"); continue
        branches = LINES[lid][2]
        flat = [s for b in branches for s in b]
        ok_set = set(seq) == set(flat)
        main_ok = any(seq[:len(b)] == b or seq[:len(b)] == b[::-1] for b in branches)
        print(f"  {lid}: TDX {len(seq)} 站 / LINES {len(set(flat))} 站，站集合相同={ok_set}，主線順序一致={main_ok}")
        if not ok_set:
            print("     TDX 多：", set(seq) - set(flat), " LINES 多：", set(flat) - set(seq))
        if not main_ok:
            print("     TDX 順序：", seq)
