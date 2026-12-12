# 專案：台北捷運人流大數據分析網站
「大數據與程式設計導論」期末專案。作者是電機系學生，會基本 Python，不熟大數據工具。

## 溝通規則
- 一律用繁體中文回覆、寫註解與文件
- 重要的技術決定用一兩句話說明原因
- 需要我決定的事（大量下載、刪除檔案、改架構、git push）先問我

## 資料
- 來源：政府資料開放平台「臺北捷運每日分時各站OD流量統計」 https://data.gov.tw/dataset/128506
- 每月一個 CSV，記錄每天每小時從 A 站進、B 站出的人次，2017 年起
- 下載：`src/download.py`（索引 117 個月，2017-01～2026-09，合計 33 GB，伺服器端限速約 12 Mbps）
- 格式：UTF-8 **帶 BOM**（讀檔用 `utf-8-sig`）、CRLF 換行、無缺值、無重複列
- 欄位說明（步驟 3 以 202609 確認）：
  | 欄位 | 範例 | 型態 | 說明 |
  |---|---|---|---|
  | 日期 | 2026-09-01 | date | 營運日 |
  | 時段 | 08 | 兩位數字串 → int8 | 整點時段，08 = 08:00～08:59（推測以進站時間歸類，官方未說明） |
  | （補充） | | | **日期是營運日：00、01 時屬於前一個營運日**（12/31 的 00 時＝1/1 凌晨；步驟 10 以跨年人潮驗證）→ 一天的時段順序是 05…23、00、01 |
  | 進站 | 台北車站 | 字串 | 刷卡進站的車站 |
  | 出站 | 市政府 | 字串 | 刷卡出站的車站 |
  | 人次 | 37 | int32 | 該時段由進站到出站的人次（≥ 0） |
- 資料特性：
  - **環狀線斷點也影響進站**：2023-05-23 起「在純環狀線車站出站」的旅次整筆消失 → 純環狀線站進站約少一半（板新 -57%），轉乘站也少（大坪林 -18%、景安 -12%），不是人變少；這些站不能直接比較斷點前後
  - 算「平均每日」時分母用該站實際有資料的天數：中原、板新、橋和 2024 年只營運約 115 天（4/3 花蓮地震後停駛），廣慈/奉天宮 2026-08-30 才通車
  - 每月約 750～850 萬列、260～320 MB；全部估計約 9.6 億列
  - 是「完整格子」：每個（日期, 時段）都列出所有進站×出站組合，沒人搭也記 0 → 人次 = 0 的列約佔 38%
  - 時段一般為 21 個：00、01、05～23（02～04 停駛）；跨年等特殊日會延長，且跨年夜凌晨的資料會出現在上個月的檔案（od_202512 內含 2026-01-01 02～05 時）
  - 進站與出站的站名清單不同（202609：進站 120 個、出站 109 個）：**環狀線（Y）的車站只出現在進站**。北捷官方回覆（2024-05-21，資料平台留言）：**自 2023-05-23 起環狀線營運權移轉新北捷運，北捷運量統計的出站不再納入環狀線車站** → 2023-05-23 是結構斷點，跨年度比較時要把環狀線出站排除，或分前後兩段處理（已驗證：2023-05-22 以前原始資料**有**環狀線出站，05-23 起完全消失，全系統每日約少 4.6 萬人次；長期比較可用「排除環狀線站」口徑）
  - 同一地名有多種寫法：大坪林／G大坪林、景安／O景安、頭前庄／O頭前庄（進站用無代號、出站用有代號）；BL板橋與 Y板橋 是不同站；「大橋頭站」名稱多一個「站」字
  - 站名統一使用「台」（無「臺」）、無前後空白；有「進出同一站」的紀錄（約佔人次 1.1%）
  - 站數會隨新站通車增加（2025：119 站 → 202609：120 站）
- 處理後資料（步驟 4）：`data/processed/od/year=YYYY/month=MM/srcYYYYMM_0.parquet`，依「該列日期」分區，檔名前綴為來源月份
  - 欄位：date, hour, origin, destination, count, weekday(1=一…7=日), is_weekend, is_holiday（政府放假日，含週末；週六補班為 False）, year, month
  - 站名已標準化，對照表 data/processed/station_alias.csv（由 src/stations.py 產生）；假日表 data/processed/holidays.csv（src/holidays.py）
  - 轉乘站合併成一站（Y板橋、BL板橋 → 板橋；G大坪林 → 大坪林 等），標準站名共 119 個，唯一來源是 src/stations.py 的 LINES
- 車站座標（步驟 5）：data/processed/stations.csv（station_name, lines, lat, lon, n_exits），lines 以「|」分隔（站名本身可能含「/」）
  - 座標＝北捷「車站出入口座標」（data.gov.tw/128428，免金鑰，BIG5）每站出口的中位數；路線為 LINES 人工整理（含支線順序，可直接畫路線）
  - TDX（金鑰在 .env）：src/tdx.py 的 `get(path)` 呼叫 API（自動換 token、429 自動重試）；原始 JSON 存 data/raw/tdx/。analysis/tdx_check.py 驗證：座標與 TDX 差距中位數 28 m、最大 112 m，6 條線站序完全一致 → stations.csv 維持現有做法
  - 查詢一律用 `from db import query`（src/db.py），view：od、holidays、station_alias
  - 寫 SQL 時 WHERE 帶 year/month 可觸發分區裁剪
- 天氣（步驟 11B）：中央氣象署 CODiS 逐時觀測，src/weather.py（`download` 下載、`build` 整理）
  - 來源：CODiS 網頁使用的 API（POST https://codis.cwa.gov.tw/api/station，type=report_date，一次一站一個月）；雙北 25 站（署屬站臺北、淡水、板橋〔～2022〕、新北〔新店，2023～〕＋ 21 個自動站），2,081 個站月，原始 JSON.gz 在 data/raw/weather/codis/（50 MB）
  - data/processed/weather.parquet（測站 × 逐時，152 萬列）：
    | 欄位 | 說明 |
    |---|---|
    | station_id | 測站代碼（46 開頭署屬站、C0 自動站；第 6 碼＝遷站次數）；清單 data/processed/weather_stations.csv |
    | time / date / hour | **時段起點**（日曆時間）：CODiS 的觀測時刻 − 1 小時，09:00 的雨量 → time 08:00，與捷運「08 時」對齊 |
    | precip | 該小時降水量 mm；微量 T 記為 0 |
    | precip_trace | 是否為 T 微量（< 0.5 mm，API 數值 -9.8；只有署屬站有） |
    | temp | 氣溫 °C（時段結束時刻的瞬時值） |
    | precip_code / temp_code | 原始特殊代碼（降水 -999.5、-999.6；氣溫 -99.5、-99.7 → 一律當缺值，CODiS 文件未列數值意義） |
  - 缺值：各站 0～3.3%（自動站較多）；署屬站解析度 0.1 mm、自動站 0.5 mm
  - data/processed/weather_mrt.parquet（捷運站 × 逐時，1,017 萬列）：每小時取「有資料的最近測站」（≤ 8 km），欄位 time, station_name, precip, temp, precip_station, precip_km, temp_station, temp_km；距離中位數 1.8 km，最遠新店約 6 km
  - **和捷運資料合併時注意營運日**：捷運 (date, hour) 的日曆時間＝date + hour，hour < 5 時再 + 1 天
  - 舊的 Open-Meteo 格點天氣（步驟 10 的 LightGBM 用）改名為 src/weather_openmeteo.py → data/processed/weather_hourly.csv
- 記憶體：pandas 全字串每列約 71 B、優化型態（category + int8/int32）約 15 B → 全部月份分別約 63 GB／13 GB，RAM 32 GB 不適合一次讀完 → 每月轉 Parquet、用 DuckDB 查詢
- 原始 CSV 很大：不要把整個檔案讀進對話，用 head、抽樣或 DuckDB 查詢檢查

## 技術與環境
- Python 3.11、pandas、DuckDB、Parquet、Streamlit、Plotly、pydeck、scikit-learn、networkx
- Windows；虛擬環境在 .venv/

## 資料夾結構
- data/raw/：原始 CSV（不進 git）
- data/processed/：清理後的 Parquet（不進 git）
- src/：共用程式（download、build_parquet、db、stations、analysis、precompute）
- analysis/：分析腳本，用 # %% 分段，可在 VS Code 逐段執行
- outputs/figures/：分析圖（PNG）
- app/：Streamlit 網站（`streamlit run app/Home.py`）；app/data/ 放網站用的聚合小檔（進 git）
  - app/data/ 由 `python src/precompute.py` 一個指令產生（約 4 分鐘，`--base-only` 24 秒），頁面只能讀這裡
  - 頁面放 app/views/ 並在 Home.py 註冊（不用 app/pages/）；讀檔、配色、地圖、頁尾一律用 app/ui.py
  - 配色：進站藍、出站橘、灰色虛線＝比較基準
- reports/findings.md：每個分析的發現與關鍵數字
- docs/notes.md：概念筆記（期末報告用）
- PROGRESS.md：進度紀錄

## 工作方式
- 開始工作前先讀 PROGRESS.md
- 先用 1 個月資料測試，正確後再跑全部
- 寫完程式要自己執行，確認沒有錯誤、輸出合理；產生的圖要打開檢查
- API 金鑰放 .env，不寫進程式、不進 git

## 每個步驟完成時（收尾）
1. 更新 PROGRESS.md：完成了什麼、關鍵數字、遇到的問題、下一步
2. 把這步用到的概念用白話寫進 docs/notes.md
3. 分析類步驟把發現寫進 reports/findings.md
4. git commit，訊息用中文說明這步做了什麼
