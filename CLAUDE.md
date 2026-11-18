# 專案：台北捷運人流大數據分析網站
「大數據與程式設計導論」期末專案。作者是電機系學生，會基本 Python，不熟大數據工具。

## 溝通規則
- 一律用繁體中文回覆、寫註解與文件
- 重要的技術決定用一兩句話說明原因
- 需要我決定的事（大量下載、刪除檔案、改架構、git push）先問我

## 資料
- 來源：政府資料開放平台「臺北捷運每日分時各站OD流量統計」 https://data.gov.tw/dataset/128506
- 每月一個 CSV，記錄每天每小時從 A 站進、B 站出的人次，2017 年起
- 欄位說明：（步驟 3 完成後補上）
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
- app/：Streamlit 網站；app/data/ 放網站用的聚合小檔（進 git）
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
