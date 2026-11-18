# 進度紀錄

每個步驟完成後新增一節（最新的放最上面）。

<!-- 範本：
## 步驟 N：標題（YYYY-MM-DD）
- 完成：
- 關鍵數字：
- 遇到的問題：
- 下一步：
-->

## 步驟 2：下載資料（2026-11-18）
- 完成：
  - src/download.py：讀線上索引 CSV（失敗時用 data/raw/index.csv 副本）、`--list` 列月份、`--estimate` 用 HEAD 請求精算大小、`--start/--end` 或 `--latest N` 下載
  - 功能：已存在就跳過、失敗重試 3 次（等 1/2/4 秒）、檔案間隔 1 秒、tqdm 進度條、開頭為 PK 時自動解壓 zip、先寫 .part 暫存檔，大小核對無誤才改名
  - 測試下載最近 1 個月（202609）成功，重跑時正確跳過
- 關鍵數字：
  - 索引 117 個月：2017-01 ～ 2026-09，沒有缺月；目前所有檔案都是 .csv（沒有 zip）
  - od_202609.csv：288.4 MB、824 萬列、30 天、120 站、21 個時段、總人次 6,427 萬（約 214 萬人次/日）
  - 全部 117 個月合計 33.0 GB（每月 260～316 MB；2020～2022 最大）；推估總列數約 9～10 億列
  - 實測下載速度約 12.7 Mbps（1.58 MB/s），瓶頸在伺服器端（不寫磁碟也一樣慢）→ 全部下載約需 6 小時
  - 磁碟：Z: 剩 2.9 TB、C: 只剩 22 GB → 資料必須放 Z:
- 遇到的問題：
  - 存 index.csv 時 Windows 把 \n 轉成 \r\n，原本的 CRLF 變成 \r\r\n；用 `newline=""` 修正
  - 原始網址是 http，改用 https 下載（Azure Blob 支援）
- 下一步：等使用者確認後下載全部月份（約 6 小時，可分批，例如一次一年）；接著步驟 3 檢查欄位與資料品質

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
