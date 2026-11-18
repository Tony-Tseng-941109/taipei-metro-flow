"""車站名稱標準化。

原始資料的站名有幾種不一致：
  1. 轉乘站在「出站」端帶路線代號（G大坪林、O景安、O頭前庄），「進站」端卻沒有
  2. 個別站名多字（大橋頭站）
  3. 可能出現「臺／台」混用或前後空白（目前資料沒有，但先防範）

用法：
    .venv\\Scripts\\python.exe src/stations.py      # 掃描 data/raw 所有月份，產生對照表
輸出：data/processed/station_alias.csv
    raw_name, std_name, rule, first_ym, last_ym, as_origin, as_destination
"""
from __future__ import annotations

import csv
import itertools
import re
import sys
from pathlib import Path

ROOT = Path(__file__).absolute().parent.parent
RAW_DIR = ROOT / "data" / "raw"
ALIAS_PATH = ROOT / "data" / "processed" / "station_alias.csv"

# 人工確認過的對照（原始名 → 標準名）
MANUAL = {
    "G大坪林": "大坪林",     # 出站端代號（G 新店線），進站端寫「大坪林」
    "O景安": "景安",         # 出站端代號（O 中和新蘆線）
    "O頭前庄": "頭前庄",     # 出站端代號（O 中和新蘆線）
    "大橋頭站": "大橋頭",    # 原始資料多一個「站」字
    "BL板橋": "板橋",        # 板南線板橋站
    "Y板橋": "板橋(環狀線)",  # 環狀線板橋站有獨立的進站紀錄，保留為另一站
}

# 已知的標準站名（2017-01～2026-09 掃描結果）；遇到不在清單內的名字就停下來，讓人工確認
KNOWN_STD = set(MANUAL.values()) | {
    "七張", "三和國中", "三民高中", "三重", "三重國小", "中原", "中和", "中山", "中山國中", "中山國小",
    "中正紀念堂", "丹鳳", "亞東醫院", "信義安和", "先嗇宮", "內湖", "公館", "六張犁", "劍南路", "劍潭",
    "動物園", "北投", "北門", "十四張", "南京三民", "南京復興", "南勢角", "南港", "南港展覽館",
    "南港軟體園區", "古亭", "台北101/世貿", "台北小巨蛋", "台北橋", "台北車站", "台大醫院", "台電大樓",
    "唭哩岸", "善導寺", "國父紀念館", "圓山", "土城", "士林", "大安", "大安森林公園", "大湖公園",
    "大直", "奇岩", "小南門", "小碧潭", "市政府", "幸福", "府中", "廣慈/奉天宮", "後山埤", "徐匯中學",
    "復興崗", "忠孝復興", "忠孝敦化", "忠孝新生", "忠義", "文德", "新北投", "新北產業園區", "新埔",
    "新埔民生", "新店", "新店區公所", "新莊", "昆陽", "明德", "景平", "景美", "木柵", "東湖", "東門",
    "松山", "松山機場", "松江南京", "板新", "橋和", "民權西路", "永安市場", "永寧", "永春", "江子翠",
    "海山", "淡水", "港墘", "石牌", "秀朗橋", "科技大樓", "竹圍", "紅樹林", "芝山", "菜寮", "萬芳社區",
    "萬芳醫院", "萬隆", "葫洲", "蘆洲", "行天宮", "西湖", "西門", "象山", "輔大", "辛亥", "迴龍", "關渡",
    "雙連", "頂埔", "頂溪", "麟光", "龍山寺",
}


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
        raise ValueError(f"發現未確認的站名，請檢查後加入 MANUAL 或 KNOWN_STD：{unknown}")

    ALIAS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(ALIAS_PATH, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"掃描 {len(files)} 個月份：{files[0].name} ～ {files[-1].name}")
    print(f"原始站名 {len(rows)} 個 → 標準站名 {len({r['std_name'] for r in rows})} 個")
    for r in rows:
        if r["rule"] != "same":
            print(f"  {r['raw_name']} → {r['std_name']}（{r['rule']}，{r['first_ym']}～{r['last_ym']}）")
    print(f"輸出 {ALIAS_PATH.relative_to(ROOT)}")
    return rows


if __name__ == "__main__":
    build_alias()
    sys.exit(0)
