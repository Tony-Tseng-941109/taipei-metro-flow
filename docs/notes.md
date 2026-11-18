# 概念筆記

用白話記錄專案中用到的概念，期末報告可直接引用。每個步驟新增一節。

<!-- 範本：
## 步驟 N：標題
### 概念名稱
- 是什麼：
- 為什麼這個專案需要它：
- 一個例子：
-->

## 步驟 1：建立開發環境

### 虛擬環境（.venv）
- 是什麼：專案專屬的一套 Python 和套件，跟電腦上其他 Python 互不干擾。
- 為什麼需要：不同專案可能需要不同版本的套件；把套件裝在 .venv 裡，別的專案升級套件也不會弄壞這個專案。
- 例子：執行 `.venv\Scripts\python.exe check_env.py` 時，用的就是這個專案自己的 Python 3.11 和套件。

### requirements.txt
- 是什麼：列出專案需要哪些套件的清單。
- 為什麼需要：換電腦或給助教重現時，一行 `pip install -r requirements.txt` 就能裝好同樣的環境。

### uv
- 是什麼：一個比 pip 快很多的 Python 套件／版本管理工具，也能直接下載指定版本的 Python。
- 為什麼用它：電腦沒有 Python 3.11，uv 可以一行指令下載並建立 3.11 的虛擬環境。

### Git 與 .gitignore
- Git：記錄程式每一次修改的版本控制工具，改壞了可以回到之前的版本。
- .gitignore：告訴 git「哪些檔案不要記錄」。原始資料動輒數 GB、可以重新下載，.venv 可以重新安裝，.env 有金鑰不能外流，所以都排除。

### import 名稱 ≠ 安裝名稱
- 安裝用 `scikit-learn`，程式裡卻是 `import sklearn`；`python-dotenv` 則是 `import dotenv`。check_env.py 因此把兩個名稱分開列。
