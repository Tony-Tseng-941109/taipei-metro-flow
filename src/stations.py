"""車站資料：站名標準化、路線、座標。

一、站名標準化（alias）
  原始 OD 資料的站名有幾種不一致：
    1. 轉乘站在「出站」端帶路線代號（G大坪林、O景安、O頭前庄、BL板橋），「進站」端卻沒有
    2. 環狀線板橋站另有獨立進站名稱（Y板橋）→ 依「轉乘站合併成一站」併入板橋
    3. 個別站名多字（大橋頭站）
    4. 可能出現「臺／台」混用或前後空白（目前資料沒有，但先防範）

二、車站座標（coords）
  來源：臺北捷運車站出入口座標（免金鑰）https://data.gov.tw/dataset/128428
  每站取所有出入口經緯度的「中位數」當作車站位置（中位數不受單一遠處出口影響）。
  路線資訊：該資料沒有路線，改用下方 LINES 人工整理的各線車站順序（含支線）。

用法：
    .venv\\Scripts\\python.exe src/stations.py          # 兩者都做
    .venv\\Scripts\\python.exe src/stations.py alias    # 只產生站名對照表
    .venv\\Scripts\\python.exe src/stations.py coords   # 只產生車站座標表
輸出：
    data/processed/station_alias.csv  raw_name, std_name, rule, first_ym, last_ym, as_origin, as_destination
    data/processed/stations.csv       station_name, lines（多條以 | 分隔）, lat, lon, n_exits
"""
from __future__ import annotations

import csv
import io
import itertools
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).absolute().parent.parent
RAW_DIR = ROOT / "data" / "raw"
PROC_DIR = ROOT / "data" / "processed"
ALIAS_PATH = PROC_DIR / "station_alias.csv"
STATIONS_PATH = PROC_DIR / "stations.csv"
EXITS_URL = (
    "https://data.taipei/api/dataset/cfa4778c-62c1-497b-b704-756231de348b"
    "/resource/307a7f61-e302-4108-a817-877ccbfca7c1/download"
)
EXITS_RAW = RAW_DIR / "metro_exits" / "exits_raw.csv"

# ---------------------------------------------------------------------------
# 路線：代號 → (中文名稱, 代表色, [車站序列, ...])；有支線的路線分成多段
# 代表色取自北捷官方路線色
# ---------------------------------------------------------------------------
LINES: dict[str, tuple[str, str, list[list[str]]]] = {
    "BR": ("文湖線", "#C48C31", [[
        "動物園", "木柵", "萬芳社區", "萬芳醫院", "辛亥", "麟光", "六張犁", "科技大樓", "大安",
        "忠孝復興", "南京復興", "中山國中", "松山機場", "大直", "劍南路", "西湖", "港墘", "文德",
        "內湖", "大湖公園", "葫洲", "東湖", "南港軟體園區", "南港展覽館",
    ]]),
    "R": ("淡水信義線", "#E3002C", [
        ["淡水", "紅樹林", "竹圍", "關渡", "忠義", "復興崗", "北投", "奇岩", "唭哩岸", "石牌", "明德",
         "芝山", "士林", "劍潭", "圓山", "民權西路", "雙連", "中山", "台北車站", "台大醫院",
         "中正紀念堂", "東門", "大安森林公園", "大安", "信義安和", "台北101/世貿", "象山", "廣慈/奉天宮"],
        ["北投", "新北投"],  # 新北投支線
    ]),
    "G": ("松山新店線", "#008659", [
        ["松山", "南京三民", "台北小巨蛋", "南京復興", "松江南京", "中山", "北門", "西門", "小南門",
         "中正紀念堂", "古亭", "台電大樓", "公館", "萬隆", "景美", "大坪林", "七張", "新店區公所", "新店"],
        ["七張", "小碧潭"],  # 小碧潭支線
    ]),
    "O": ("中和新蘆線", "#F8B61C", [
        ["南勢角", "景安", "永安市場", "頂溪", "古亭", "東門", "忠孝新生", "松江南京", "行天宮",
         "中山國小", "民權西路", "大橋頭", "台北橋", "菜寮", "三重", "先嗇宮", "頭前庄", "新莊",
         "輔大", "丹鳳", "迴龍"],
        ["大橋頭", "三重國小", "三和國中", "徐匯中學", "三民高中", "蘆洲"],  # 蘆洲支線
    ]),
    "BL": ("板南線", "#0070BD", [[
        "頂埔", "永寧", "土城", "海山", "亞東醫院", "府中", "板橋", "新埔", "江子翠", "龍山寺", "西門",
        "台北車站", "善導寺", "忠孝新生", "忠孝復興", "忠孝敦化", "國父紀念館", "市政府", "永春",
        "後山埤", "昆陽", "南港", "南港展覽館",
    ]]),
    "Y": ("環狀線", "#FFDB00", [[
        "大坪林", "十四張", "秀朗橋", "景平", "景安", "中和", "橋和", "中原", "板新", "板橋",
        "新埔民生", "頭前庄", "幸福", "新北產業園區",
    ]]),
}


def station_lines() -> dict[str, list[str]]:
    """每站經過的路線代號（依 LINES 的順序）。"""
    result: dict[str, list[str]] = {}
    for code, (_, _, segments) in LINES.items():
        for seg in segments:
            for s in seg:
                if code not in result.setdefault(s, []):
                    result[s].append(code)
    return result


# ---------------------------------------------------------------------------
# 站名標準化
# ---------------------------------------------------------------------------
MANUAL = {
    "G大坪林": "大坪林",  # 出站端代號（G 松山新店線），進站端寫「大坪林」
    "O景安": "景安",      # 出站端代號（O 中和新蘆線）
    "O頭前庄": "頭前庄",  # 出站端代號（O 中和新蘆線）
    "大橋頭站": "大橋頭",  # 原始資料多一個「站」字
    "BL板橋": "板橋",     # 板南線板橋站
    "Y板橋": "板橋",      # 環狀線板橋站；轉乘站合併成一站
}

# 標準站名的唯一來源就是 LINES：不在任何路線上的名字一律視為「未確認」
KNOWN_STD = set(station_lines())


def basic_clean(name: str) -> str:
    """通用規則：去前後空白（含全形）、臺→台。"""
    return name.strip().strip("　").replace("臺", "台")


def standardize(raw: str) -> tuple[str, str]:
    """回傳 (標準名, 套用的規則)。"""
    cleaned = basic_clean(raw)
    if cleaned in MANUAL:
        return MANUAL[cleaned], "manual"
    if cleaned != raw:
        return cleaned, "clean"
    return raw, "same"


def scan_names(path: Path, n_rows: int = 30000) -> tuple[set[str], set[str]]:
    """只讀檔案開頭幾萬列：資料是完整格子，第一個（日期, 時段）就含所有 OD 組合。"""
    origins, dests = set(), set()
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        next(reader)
        for row in itertools.islice(reader, n_rows):
            origins.add(row[2])
            dests.add(row[3])
    return origins, dests


def build_alias() -> list[dict]:
    files = sorted(RAW_DIR.glob("od_*.csv"))
    info: dict[str, dict] = {}
    for p in files:
        ym = re.search(r"od_(\d{6})", p.name).group(1)
        origins, dests = scan_names(p)
        for name in origins | dests:
            d = info.setdefault(name, {"first_ym": ym, "last_ym": ym, "as_origin": False, "as_destination": False})
            d["last_ym"] = ym
            d["as_origin"] |= name in origins
            d["as_destination"] |= name in dests

    rows, unknown = [], []
    for raw in sorted(info):
        std, rule = standardize(raw)
        if std not in KNOWN_STD:
            unknown.append(raw)
        rows.append({"raw_name": raw, "std_name": std, "rule": rule, **info[raw]})
    if unknown:
        raise ValueError(f"發現未確認的站名，請檢查後加入 MANUAL 或 LINES：{unknown}")

    ALIAS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(ALIAS_PATH, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"[alias] 掃描 {len(files)} 個月份：{files[0].name} ～ {files[-1].name}")
    print(f"[alias] 原始站名 {len(rows)} 個 → 標準站名 {len({r['std_name'] for r in rows})} 個")
    for r in rows:
        if r["rule"] != "same":
            print(f"  {r['raw_name']} → {r['std_name']}（{r['rule']}，{r['first_ym']}～{r['last_ym']}）")
    print(f"[alias] 輸出 {ALIAS_PATH.relative_to(ROOT)}")
    return rows


# ---------------------------------------------------------------------------
# 車站座標
# ---------------------------------------------------------------------------
def exit_to_station(exit_name: str) -> str:
    """出入口名稱 → 站名。例：「頂埔站出口1」→ 頂埔、「台北車站M5」→ 台北車站、「南港展覽館站出口2A」→ 南港展覽館"""
    m = re.match(r"^(台北車站)M\d+$", exit_name)
    if m:
        return m.group(1)
    m = re.match(r"^(.+?)站出口[\dA-Za-z]*$", exit_name)
    if m:
        return m.group(1)
    raise ValueError(f"無法解析出入口名稱：{exit_name}")


def load_exits(refresh: bool = False) -> list[dict]:
    """下載（或讀取已存的）出入口座標。原始檔是 BIG5（cp950）編碼。"""
    if refresh or not EXITS_RAW.exists():
        import requests

        EXITS_RAW.parent.mkdir(parents=True, exist_ok=True)
        resp = requests.get(EXITS_URL, timeout=60)
        resp.raise_for_status()
        EXITS_RAW.write_bytes(resp.content)
    text = EXITS_RAW.read_bytes().decode("cp950")
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        rows.append({
            "exit": r["出入口名稱"].strip(),
            "station": basic_clean(exit_to_station(r["出入口名稱"].strip())),
            "lon": float(r["經度"]),
            "lat": float(r["緯度"]),
        })
    return rows


# 出入口資料與標準站名寫法不同的對照（目前沒有；比對後若有缺漏就加在這裡）
EXIT_NAME_FIX: dict[str, str] = {}


def build_stations(refresh: bool = False) -> list[dict]:
    exits = load_exits(refresh)
    by_station: dict[str, list[dict]] = {}
    for e in exits:
        by_station.setdefault(EXIT_NAME_FIX.get(e["station"], e["station"]), []).append(e)

    lines = station_lines()
    only_exits = sorted(set(by_station) - set(lines))
    only_lines = sorted(set(lines) - set(by_station))
    if only_exits or only_lines:
        raise ValueError(f"站名對不上：只在出入口資料 {only_exits}；只在路線表 {only_lines}（請補 EXIT_NAME_FIX）")

    rows = []
    for name in sorted(lines, key=lambda s: (lines[s][0], s)):
        es = by_station[name]
        rows.append({
            "station_name": name,
            "lines": "|".join(lines[name]),  # 用 | 分隔：站名本身可能含「/」（台北101/世貿）
            "lat": round(statistics.median(e["lat"] for e in es), 6),
            "lon": round(statistics.median(e["lon"] for e in es), 6),
            "n_exits": len(es),
        })

    # 合理性檢查：都在大台北範圍內
    for r in rows:
        if not (24.9 < r["lat"] < 25.2 and 121.3 < r["lon"] < 121.7):
            raise ValueError(f"座標超出大台北範圍：{r}")

    PROC_DIR.mkdir(parents=True, exist_ok=True)
    with open(STATIONS_PATH, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    n_transfer = sum("|" in r["lines"] for r in rows)
    print(f"[coords] 出入口 {len(exits)} 個 → 車站 {len(rows)} 站（轉乘站 {n_transfer} 站）")
    print(f"[coords] 輸出 {STATIONS_PATH.relative_to(ROOT)}")
    return rows


def check_coverage() -> None:
    """比對 OD 資料出現過的每個原始站名，是否都能對到座標表裡的一站。"""
    with open(ALIAS_PATH, encoding="utf-8") as f:
        alias = list(csv.DictReader(f))
    with open(STATIONS_PATH, encoding="utf-8") as f:
        coords = {r["station_name"] for r in csv.DictReader(f)}
    direct = [a for a in alias if a["raw_name"] in coords]
    mapped = [a for a in alias if a["raw_name"] not in coords and a["std_name"] in coords]
    missing = [a for a in alias if a["std_name"] not in coords]
    print(f"[check] OD 原始站名 {len(alias)} 個：直接對到座標 {len(direct)} 個、經對照表補上 {len(mapped)} 個、仍對不到 {len(missing)} 個")
    for a in mapped:
        print(f"  原始「{a['raw_name']}」對不到座標 → 對照為「{a['std_name']}」")
    unused = coords - {a["std_name"] for a in alias}
    if unused:
        print(f"[check] 座標表有、但 OD 資料沒出現的車站：{sorted(unused)}")
    if missing:
        raise ValueError(f"仍有站名對不到座標：{[a['raw_name'] for a in missing]}")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("alias", "all"):
        build_alias()
    if what in ("coords", "all"):
        build_stations(refresh="--refresh" in sys.argv)
    check_coverage()
    sys.exit(0)
