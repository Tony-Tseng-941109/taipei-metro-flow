"""下載臺北捷運每日分時各站 OD 流量統計資料。

資料來源：政府資料開放平台 https://data.gov.tw/dataset/128506
索引 CSV 每一列指向一個月份的資料檔（欄位：SeqNo, 西元年, 月, URL, 說明/備註）。

用法（在專案根目錄執行）：
    .venv\\Scripts\\python.exe src/download.py --list                  # 列出可用月份
    .venv\\Scripts\\python.exe src/download.py --estimate              # 估算全部大小（只送 HEAD，不下載）
    .venv\\Scripts\\python.exe src/download.py --latest 1              # 下載最近 1 個月
    .venv\\Scripts\\python.exe src/download.py --start 202401 --end 202412

輸出：data/raw/od_YYYYMM.csv（已存在就跳過）
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
import time
import zipfile
from pathlib import Path

import requests
from tqdm import tqdm

INDEX_URL = (
    "https://data.taipei/api/dataset/63f31c7e-7fc3-418b-bd82-b95158755b4d"
    "/resource/eb481f58-1238-4cff-8caa-fa7bb20cb4f4/download"
)
ROOT = Path(__file__).absolute().parent.parent
RAW_DIR = ROOT / "data" / "raw"
INDEX_PATH = RAW_DIR / "index.csv"

RETRIES = 3          # 失敗重試次數
SLEEP_BETWEEN = 1.0  # 每個檔案之間間隔秒數，避免對伺服器造成負擔
TIMEOUT = 60         # 連線 / 讀取逾時秒數
CHUNK = 1024 * 1024  # 串流下載每次讀 1 MB，不會把整個檔案放進記憶體


def request_with_retry(method: str, url: str, **kwargs) -> requests.Response:
    """送出 HTTP 請求，失敗時重試，每次等待時間加倍（1、2、4 秒）。"""
    for attempt in range(1, RETRIES + 1):
        try:
            resp = requests.request(method, url, timeout=TIMEOUT, **kwargs)
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            if attempt == RETRIES:
                raise
            wait = 2 ** (attempt - 1)
            print(f"  第 {attempt} 次失敗（{e}），{wait} 秒後重試…", file=sys.stderr)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def load_index() -> list[dict]:
    """下載索引 CSV（失敗時用上次存下的副本），回傳 [{ym, year, month, url}, ...]，依月份排序。"""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    try:
        text = request_with_retry("GET", INDEX_URL).content.decode("utf-8-sig")
        # newline="" 保留原本的 CRLF，避免 Windows 再把 \n 轉成 \r\n 變成 \r\r\n
        INDEX_PATH.write_text(text, encoding="utf-8", newline="")
    except requests.RequestException as e:
        if not INDEX_PATH.exists():
            raise
        print(f"索引下載失敗（{e}），改用本機副本 {INDEX_PATH}", file=sys.stderr)
        text = INDEX_PATH.read_text(encoding="utf-8-sig")

    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        year, month = int(r["西元年"]), int(r["月"])
        # 原始網址是 http，Azure Blob 也支援 https，改用加密連線
        url = r["URL"].strip().replace("http://", "https://", 1)
        rows.append({"ym": f"{year}{month:02d}", "year": year, "month": month, "url": url})
    rows.sort(key=lambda r: r["ym"])
    return rows


def out_path(ym: str) -> Path:
    return RAW_DIR / f"od_{ym}.csv"


def download_one(item: dict) -> Path:
    """下載單一月份。先寫到 .part 暫存檔，完成後才改名，避免中斷時留下不完整的檔案被誤認為已下載。"""
    dest = out_path(item["ym"])
    tmp = dest.with_suffix(".part")
    resp = request_with_retry("GET", item["url"], stream=True)
    total = int(resp.headers.get("Content-Length", 0)) or None
    with open(tmp, "wb") as f, tqdm(
        total=total, unit="B", unit_scale=True, unit_divisor=1024,
        desc=f"od_{item['ym']}", leave=True,
    ) as bar:
        for chunk in resp.iter_content(CHUNK):
            f.write(chunk)
            bar.update(len(chunk))
    if total is not None and tmp.stat().st_size != total:
        tmp.unlink()
        raise IOError(f"{item['ym']} 大小不符：預期 {total}，實際 {tmp.stat().st_size}")

    # 檔案開頭是 PK 代表其實是 zip：解出裡面的 CSV
    with open(tmp, "rb") as f:
        is_zip = f.read(2) == b"PK"
    if is_zip:
        with zipfile.ZipFile(tmp) as zf:
            csvs = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if len(csvs) != 1:
                raise IOError(f"{item['ym']} zip 內 CSV 數量為 {len(csvs)}，預期 1")
            with zf.open(csvs[0]) as src, open(dest, "wb") as dst:
                while chunk := src.read(CHUNK):
                    dst.write(chunk)
        tmp.unlink()
        print(f"  已解壓 zip → {dest.name}")
    else:
        tmp.replace(dest)
    return dest


def select(rows: list[dict], start: str | None, end: str | None, latest: int | None) -> list[dict]:
    if latest:
        return rows[-latest:]
    return [r for r in rows if (not start or r["ym"] >= start) and (not end or r["ym"] <= end)]


def fmt_size(n: float) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def estimate(rows: list[dict]) -> None:
    """只送 HEAD 請求讀 Content-Length，加總得到精確的總大小。"""
    sizes = {}
    for r in tqdm(rows, desc="查詢檔案大小"):
        resp = request_with_retry("HEAD", r["url"])
        sizes[r["ym"]] = int(resp.headers.get("Content-Length", 0))
    total = sum(sizes.values())
    by_year: dict[int, list[int]] = {}
    for r in rows:
        by_year.setdefault(r["year"], []).append(sizes[r["ym"]])
    print("\n年份  月數  合計        平均/月")
    for y, s in sorted(by_year.items()):
        print(f"{y}  {len(s):>3}  {fmt_size(sum(s)):>10}  {fmt_size(sum(s) / len(s)):>10}")
    print(f"\n全部 {len(rows)} 個月：{fmt_size(total)}")
    # 12 Mbps 是步驟 2 實測速度（瓶頸在伺服器端，不是本機網路或 NAS）
    for mbps in (12, 50, 100):
        secs = total / (mbps * 1e6 / 8) + len(rows) * SLEEP_BETWEEN
        print(f"  以 {mbps} Mbps 下載約需 {secs / 3600:.1f} 小時")


def main() -> int:
    p = argparse.ArgumentParser(description="下載臺北捷運 OD 流量資料")
    p.add_argument("--start", help="起始月份 YYYYMM（含）")
    p.add_argument("--end", help="結束月份 YYYYMM（含）")
    p.add_argument("--latest", type=int, help="只下載最近 N 個月")
    p.add_argument("--list", action="store_true", help="列出可用月份後結束")
    p.add_argument("--estimate", action="store_true", help="估算所選月份總大小（不下載）")
    args = p.parse_args()

    rows = load_index()
    print(f"索引共 {len(rows)} 個月份：{rows[0]['ym']} ～ {rows[-1]['ym']}")
    if args.list:
        for y in sorted({r["year"] for r in rows}):
            ms = [r["month"] for r in rows if r["year"] == y]
            print(f"  {y}：{min(ms)}–{max(ms)} 月（{len(ms)} 個月）")
        return 0

    chosen = select(rows, args.start, args.end, args.latest)
    if args.estimate:
        estimate(chosen or rows)
        return 0
    if not (args.start or args.end or args.latest):
        p.error("請用 --latest N 或 --start/--end 指定月份（避免意外下載全部）")
    if not chosen:
        print("沒有符合的月份")
        return 1

    failed = []
    for i, item in enumerate(chosen):
        dest = out_path(item["ym"])
        if dest.exists():
            print(f"od_{item['ym']} 已存在（{fmt_size(dest.stat().st_size)}），跳過")
            continue
        try:
            t0 = time.time()
            download_one(item)
            secs = time.time() - t0
            size = dest.stat().st_size
            print(f"  {dest.name}：{fmt_size(size)}，{secs:.0f} 秒（{size / secs / 1e6 * 8:.0f} Mbps）")
        except Exception as e:
            print(f"✘ {item['ym']} 下載失敗：{e}", file=sys.stderr)
            failed.append(item["ym"])
        if i < len(chosen) - 1:
            time.sleep(SLEEP_BETWEEN)

    if failed:
        print(f"\n失敗 {len(failed)} 個月：{', '.join(failed)}（重新執行即可只補下載這些）")
        return 1
    print("\n完成 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
