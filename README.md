# 🚇 台北捷運人流大數據分析

從 2017 年至 2026 年 9 月、每天每小時、站到站的搭乘紀錄（**9.59 億筆、69 億人次**），看台北人怎麼移動。
「大數據與程式設計導論」期末專案。

**網站：** https://taipei-metro-flow.streamlit.app/ （免費主機，太久沒人用會休眠，第一次開啟可能要等一下）

![動態熱力地圖：工作日早上 8 時的進站人次](docs/images/heatmap.png)

## 網站功能

| 頁面 | 內容 |
|---|---|
| 熱力地圖 | 播放一天 24 小時的人潮，可選年平均或指定某一天 |
| 車站查詢 | 任一站的 24 小時曲線、最常去的 10 個目的地、歷年運量 |
| 車站分群 | 用 K-means 依人流曲線的形狀，分成住宅、辦公等 4 型 |
| 異常事件 | 自動找出颱風假、跨年夜等偏離平常的日子 |
| 疫情前後 | 2025 年與 2019 年的恢復率、2021 年三級警戒的降幅 |
| 天氣影響 | 下雨時哪些站人變少、哪些站反而變多 |

| 車站查詢 | 疫情前後 |
|---|---|
| ![車站查詢](docs/images/station.png) | ![疫情前後比較](docs/images/covid.png) |

## 主要發現

- **通勤回來了，假日休閒沒有**：各站相對 2019 年的恢復率中位數，工作日 99.8%，放假日 91.6%。
- **雨天直接比平均會得到相反結論**：表面上雨天多 2.0%，控制車站、星期、時段後其實少 1.6%。
- **異常偵測**：10 天颱風假與 9 次跨年夜全部偵測到。
- **大數據處理**：33 GB 的 CSV 轉成 Parquet 後是 622 MB；網站只讀約 33 MB 的聚合小檔。

完整結果與數字見 [reports/findings.md](reports/findings.md)，概念說明見 [docs/notes.md](docs/notes.md)。

## 在自己的電腦執行

開網站需要 Python 3.10 以上，完整重現需要 3.11 以上。以下指令是 Windows PowerShell，在專案根目錄執行。

### 只想開網站

網站用的資料已經在 `app/data/`，不必下載原始資料。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r app/requirements.txt
.venv\Scripts\python.exe -m streamlit run app/Home.py
```

### 從原始資料完整重現

需要約 35 GB 磁碟空間；下載約 6 小時（伺服器限速），其餘約 1.5 小時。

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 1. 下載 117 個月的 OD 資料（可中斷，重跑會跳過已完成的月份）
.venv\Scripts\python.exe src/download.py --start 201701 --end 202609

# 2. 假日表、站名對照與車站座標
.venv\Scripts\python.exe src/holidays.py
.venv\Scripts\python.exe src/stations.py

# 3. CSV → 分區 Parquet，並自動對帳
.venv\Scripts\python.exe src/build_parquet.py --all

# 4. 捷運廣場活動、氣象觀測
.venv\Scripts\python.exe src/plaza_events.py
.venv\Scripts\python.exe src/weather.py download
.venv\Scripts\python.exe src/weather.py build

# 5. 產生網站需要的所有檔案（約 5 分鐘）
$env:PYTHONUTF8 = "1"
.venv\Scripts\python.exe src/precompute.py
```

檢查每頁載入時間：`.venv\Scripts\python.exe analysis/page_speed.py`

> 氣象署網站不建議以自動擷取方式取用資料。`src/weather.py` 每次請求間隔 1 秒、不重複下載；除非需要更新，請不要重跑。

## 專案結構

```
app/          Streamlit 網站（Home.py 入口、views/ 各頁、ui.py 共用、data/ 聚合小檔）
src/          下載、清理、查詢、預先聚合
analysis/     分析腳本（# %% 分段，可在 VS Code 逐段執行）
outputs/      分析圖
reports/      分析發現
docs/         概念筆記
data/         原始與處理後資料（不進 git）
```

## 限制

- 只有「哪一站進、哪一站出」的人次，看不到轉乘路徑，也沒有任何個人資料。
- 2023-05-23 起環狀線移轉新北捷運，搭往純環狀線車站的旅次不在資料裡，環狀線沿線各站不能直接比較前後。
- 下雨、疫情等分析是觀察到的相關，不能證明因果。

## 資料來源與授權

本專案為學生作業，與下列機關無關，也未獲其認可或推薦。

**政府資料開放授權條款－第 1 版**

- 臺北大眾捷運股份有限公司 2017～2026 年 [臺北捷運各站分時進出量統計](https://data.gov.tw/dataset/128506)（每日分時各站 OD 流量統計資料）
- 臺北大眾捷運股份有限公司 2026 年 [臺北捷運車站出入口座標](https://data.gov.tw/dataset/128428)
- 臺北大眾捷運股份有限公司 2017～2026 年 [臺北捷運廣場各場地活動日期及名稱](https://data.gov.tw/dataset/128521)
- 行政院人事行政總處 2017～2027 年 [中華民國政府行政機關辦公日曆表](https://data.gov.tw/dataset/14718)

此開放資料依政府資料開放授權條款 (Open Government Data License) 進行公眾釋出，使用者於遵守本條款各項規定之前提下，得利用之。
政府資料開放授權條款：https://data.gov.tw/license

**其他**

- 交通部中央氣象署 [CODiS 氣候觀測資料查詢服務](https://codis.cwa.gov.tw/StationData)，依其[政府網站資料開放宣告](https://www.cwa.gov.tw/V8/C/information.html)使用
- 臺北市政府人事處 [歷次天然災害停班停課訊息](https://dop.gov.taipei/cp.aspx?n=EFE42F770DFD63FB)
- 地圖底圖：© OpenStreetMap contributors、© CARTO

上述資料皆經本專案清理、合併與聚合，如有錯誤與原提供機關無關。
