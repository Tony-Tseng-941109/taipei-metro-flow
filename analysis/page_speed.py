"""測量網站每一頁的載入時間：第一次（沒有快取）與再次操作（有快取）。

做法：用 Streamlit 的 AppTest 在程式裡直接執行每一頁，不含瀏覽器繪圖與網路時間。
用法：.venv\\Scripts\\python.exe analysis/page_speed.py      # 任何一頁超過 3 秒就回傳錯誤
"""
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).absolute().parent.parent
sys.path.insert(0, str(ROOT / "app"))
logging.disable(logging.WARNING)

import streamlit as st  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

LIMIT = 3.0


def run(path: Path) -> float:
    t0 = time.perf_counter()
    at = AppTest.from_file(str(path), default_timeout=120).run()
    sec = time.perf_counter() - t0
    if at.exception:
        raise SystemExit(f"{path.name} 執行錯誤：{at.exception[0].value}")
    return sec


def main() -> int:
    pages = [ROOT / "app" / "Home.py", *sorted((ROOT / "app" / "views").glob("*.py"))]
    run(pages[0])                       # 暖身：第一次會載入 plotly、pydeck 等套件，不算進頁面時間
    slow = []
    print("頁面｜第一次（秒）｜再次操作（秒）")
    for p in pages:
        st.cache_data.clear()
        first, again = run(p), run(p)
        print(f"{p.stem}｜{first:.2f}｜{again:.2f}{'  ← 超過 3 秒' if first > LIMIT else ''}")
        if first > LIMIT:
            slow.append(p.stem)
    print("全部在 3 秒內 ✔" if not slow else f"需要最佳化：{'、'.join(slow)}")
    return 1 if slow else 0


if __name__ == "__main__":
    raise SystemExit(main())
