# 進度紀錄

每個步驟完成後新增一節（最新的放最上面）。

<!-- 範本：
## 步驟 N：標題（YYYY-MM-DD）
- 完成：
- 關鍵數字：
- 遇到的問題：
- 下一步：
-->

## 步驟 4：清理資料並轉成 Parquet（2026-11-18，單月測試完成，待確認跑全部）
- 完成：
  - src/holidays.py：從 data.gov.tw API（資料集 14718）抓 106～116 年辦公日曆，同一年有「更新」版優先（114 年更新版為 BIG5），輸出 data/processed/holidays.csv（2017-01-01～2027-12-31，4,017 天）
  - src/stations.py：掃描 data/raw 每個月份開頭的資料，產生 data/processed/station_alias.csv；遇到未知站名就報錯
  - src/build_parquet.py：DuckDB 逐月轉檔，英文欄位＋型態轉換＋站名標準化＋ year/month/weekday/is_weekend/is_holiday，輸出 data/processed/od/year=YYYY/month=MM/srcYYYYMM_0.parquet，並自動對帳
  - src/db.py：`query(sql)` → DataFrame；提供 od、holidays、station_alias 三個 view
  - analysis/benchmark.py：CSV vs Parquet 的大小與查詢時間，各方法結果須一致
- 關鍵數字（202512 測試）：
  - 8,418,060 列 → 8,418,060 列，人次 70,016,035 = 70,016,035 ✔
  - CSV 294 MB → Parquet 5.8 MB（51 倍），轉檔 19 秒
  - 2026-01-01 的 51,408 列正確寫入 year=2026/month=01/
  - 站名：原始 123 個 → 標準 120 個（G大坪林→大坪林、O景安→景安、O頭前庄→頭前庄、大橋頭站→大橋頭、BL板橋→板橋、Y板橋→板橋(環狀線)）
  - 2017-01～2026-09 期間沒有站名更改，只有新增（環狀線 2020、廣慈/奉天宮 202609 首次出現）
  - 效能（單月）：pandas 全欄位 16.7 秒 → DuckDB 查 Parquet 1.2 秒（快取後 0.1 秒）
- 遇到的問題：
  - `Path.resolve()` 把 Z: 展開成 UNC 路徑，DuckDB 無法建立資料夾 → 全部改用 `absolute()`
  - benchmark 一開始 CSV 與 Parquet 結果差 3,657：CSV 寫法把檔內 2026-01-01 算進 2025 年 → 改成以日期判斷年份
  - 步驟 3 的 9/25 人次偏低：辦公日曆顯示是中秋節
- 下一步：
  - 使用者確認後轉換全部月份（需等下載完成）；之後重跑 src/stations.py（2020～2023 年可能有新的站名寫法）與 benchmark（整年）
  - 全部轉完後檢查：跨月份的重複列（例如元旦凌晨是否同時出現在 12 月與 1 月的檔案）

## 步驟 3：資料初探（2026-11-18）
- 完成：
  - analysis/01_explore.py（# %% 分段）：編碼偵測、欄位／型態／缺值、基本統計、OD 組合結構、怪資料檢查、站名檢查、記憶體估算、3 張圖
  - CLAUDE.md「資料」段落補上欄位說明與資料特性
  - reports/findings.md 新增「分析 01」
- 關鍵數字（202609）：UTF-8 帶 BOM；8,240,400 列；30 天 × 21 時段 × 120 進站 × 109 出站；日均 214.2 萬人次；人次 0 佔 38%；pandas 讀取 13.5 秒
- 記憶體（RAM 32 GB）：全部 9.6 億列，全字串約 63 GB、優化型態約 13 GB → 不用 pandas 一次讀完，改用 Parquet + DuckDB
- 遇到的問題：
  - 進站／出站站名清單不同：環狀線站只在進站（**已確認**：使用者找到北捷官方回覆，2023-05-23 起環狀線移轉新北捷運，出站不再納入環狀線站 → 結構斷點，下載 2023 年資料後要驗證斷點前後差異）；轉乘站寫法不一致（大坪林 vs G大坪林 等）→ 步驟 4 之後要建站名對照表（src/stations.py）
  - 「時段」是以進站還是出站時間歸類，官方未說明（推測進站）
  - 9/25 人次偏低原因待查
  - pandas 3.x 棄用 `dayofweek`，改用 `day_of_week`
- 下一步：步驟 4（轉 Parquet）；可同時在背景下載其餘 104 個月（約 5 小時，待使用者確認）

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

### 步驟 2 補充：下載 2025 全年（2026-11-18）
- 完成：下載 202501～202512 共 12 個檔，3.4 GB，耗時約 40 分鐘（每檔約 200 秒，穩定 12 Mbps），無失敗、無殘留 .part
- 目前 data/raw/ 有 13 個月：2025 全年 + 202609
- DuckDB 逐月檢查（2025）：每月 756 萬～842 萬列、119 站（202609 為 120 站，多一站）、日均 194～222 萬人次；1 月底人次明顯偏低（農曆春節，1/28 除夕僅 79 萬）
- 步驟 3 要處理的資料品質問題：
  1. **跨月份的日期**：od_202512 內含 2026-01-01 的 02～05 時（跨年夜延長營運，約 11 萬人次）；2025-01-01 在 od_202501 只有 20 個時段 → 推測缺的時段在 od_202412。合併多月時要以「日期」欄為準，並檢查重複列
  2. **時段不固定**：一般日為 21 個時段（00、01、05～23，02～04 停駛）；特殊日會多（如 2025-11-01 有 23 個時段）
  3. **OD 組合不是 119×119**：每個時段 12,852 列（= 119 × 108），代表部分起訖組合沒有出現，要在步驟 3 確認是哪些
  4. 站數從 119 變成 120：之後需要處理新站與站名對照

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
