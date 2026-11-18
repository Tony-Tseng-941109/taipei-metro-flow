"""檢查開發環境：Python 版本與 requirements.txt 中的套件是否都能匯入。

執行方式：.venv\\Scripts\\python.exe check_env.py
"""
import importlib
import importlib.metadata
import sys

# (pip 套件名, import 名稱)；兩者不同時要分開寫，例如 scikit-learn → sklearn
PACKAGES = [
    ("pandas", "pandas"),
    ("pyarrow", "pyarrow"),
    ("duckdb", "duckdb"),
    ("numpy", "numpy"),
    ("requests", "requests"),
    ("tqdm", "tqdm"),
    ("python-dotenv", "dotenv"),
    ("scikit-learn", "sklearn"),
    ("networkx", "networkx"),
    ("matplotlib", "matplotlib"),
    ("plotly", "plotly"),
    ("pydeck", "pydeck"),
    ("streamlit", "streamlit"),
    ("ipykernel", "ipykernel"),
]


def main() -> int:
    print(f"Python {sys.version.split()[0]}  ({sys.executable})")
    if sys.version_info[:2] != (3, 11):
        print("  ⚠ 預期 Python 3.11")

    failed = []
    for pip_name, mod_name in PACKAGES:
        try:
            importlib.import_module(mod_name)
            # 從安裝紀錄讀版本號（有些套件沒有 __version__ 屬性）
            version = importlib.metadata.version(pip_name)
            print(f"  ✔ {pip_name:<14} {version}")
        except Exception as e:  # 匯入失敗就記下來
            print(f"  ✘ {pip_name:<14} 匯入失敗：{e}")
            failed.append(pip_name)

    # 簡單功能測試：DuckDB 能直接查 pandas DataFrame
    import duckdb
    import pandas as pd

    df = pd.DataFrame({"站": ["台北車站", "市政府"], "人次": [100, 50]})
    # DuckDB 2.0 起查詢結果不再提供 fetchone()，改用 fetchall()
    total = duckdb.sql("SELECT SUM(人次) AS s FROM df").fetchall()[0][0]
    print(f"  DuckDB 查詢 pandas 測試：總人次 = {total}（應為 150）")

    if failed:
        print(f"\n有 {len(failed)} 個套件失敗：{', '.join(failed)}")
        return 1
    print("\n全部套件正常 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
