# 進度紀錄

每個步驟完成後新增一節（最新的放最上面）。

<!-- 範本：
## 步驟 N：標題（YYYY-MM-DD）
- 完成：
- 關鍵數字：
- 遇到的問題：
- 下一步：
-->

## 步驟 1：建立開發環境（2026-11-18）
- 完成：
  - 依 CLAUDE.md 建立資料夾骨架（data/raw、data/processed、src、analysis、outputs/figures、app/data、reports、docs）；空資料夾放 .gitkeep 讓 git 能追蹤
  - 用 uv 下載 Python 3.11.15 並建立 .venv（電腦原本只有 3.12 / 3.14）
  - requirements.txt（14 個套件，各附用途註解）安裝完成
  - .gitignore：排除 data/raw、data/processed、.venv、.env、快取檔
  - check_env.py：檢查 Python 版本、14 個套件可匯入，並做 DuckDB 查 pandas 的小測試 → 全部通過
  - 建立 PROGRESS.md、docs/notes.md、reports/findings.md 範本
  - git init（分支 main）
- 關鍵數字（主要套件版本）：pandas 3.1.1、pyarrow 26.0.1、duckdb 2.0.0、numpy 2.4.6、scikit-learn 1.9.1、networkx 3.6.1、matplotlib 3.11.2、plotly 7.1.0、pydeck 0.9.3、streamlit 1.67.0
- 遇到的問題：
  - 專案在 NAS（Z: = \\BeeStation）上：套件安裝花了 10 分鐘以上，匯入全部套件也明顯偏慢。之後若太慢，可考慮把 .venv 移到本機 C:（需改 CLAUDE.md，待決定）
  - git 對網路磁碟回報「dubious ownership」，需使用者自行執行 `git config --global --add safe.directory ...` 後才能 commit
  - DuckDB 2.0 移除了查詢結果的 `fetchone()`，要改用 `fetchall()`；網路上很多舊範例會用 fetchone，要注意
- 下一步：步驟 2（依提示詞文件）
