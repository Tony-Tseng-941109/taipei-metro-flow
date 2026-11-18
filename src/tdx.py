"""TDX 運輸資料流通服務 API 的共用工具。

金鑰從專案根目錄的 .env 讀取（TDX_CLIENT_ID、TDX_CLIENT_SECRET），不寫在程式裡。
流程（OAuth 2.0 client credentials）：
  1. 用 Client Id / Secret 向認證伺服器換一個 access token（有效約 1 天）
  2. 之後每次呼叫 API 都在 header 帶上 `Authorization: Bearer <token>`

用法：
  from tdx import get
  data = get("/v2/Rail/Metro/Station/TRTC")
執行 `python src/tdx.py` 會測試金鑰是否可用。
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).absolute().parent.parent
AUTH_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
API_BASE = "https://tdx.transportdata.tw/api/basic"

_token: str | None = None
_token_expire = 0.0


def get_token() -> str:
    """取得 access token；同一次執行中會重複使用，快到期才重新申請。"""
    global _token, _token_expire
    if _token and time.time() < _token_expire - 60:
        return _token
    load_dotenv(ROOT / ".env")
    cid, secret = os.getenv("TDX_CLIENT_ID"), os.getenv("TDX_CLIENT_SECRET")
    if not cid or not secret:
        raise RuntimeError("找不到 TDX_CLIENT_ID / TDX_CLIENT_SECRET，請確認專案根目錄的 .env")
    r = requests.post(AUTH_URL, data={"grant_type": "client_credentials", "client_id": cid,
                                      "client_secret": secret}, timeout=30)
    if r.status_code != 200:
        # 只印狀態碼與錯誤類型，不印金鑰
        raise RuntimeError(f"TDX 認證失敗（HTTP {r.status_code}）：{r.json().get('error_description', r.text[:200])}")
    j = r.json()
    _token, _token_expire = j["access_token"], time.time() + j.get("expires_in", 3600)
    return _token


def get(path: str, params: dict | None = None, retries: int = 5):
    """呼叫 TDX API，回傳解析後的 JSON。path 例如 '/v2/Rail/Metro/Station/TRTC'。
    TDX 有每秒呼叫次數限制，太頻繁會回 HTTP 429 → 等 3、6、12… 秒後重試。
    """
    params = {"$format": "JSON", **(params or {})}
    for i in range(retries):
        r = requests.get(API_BASE + path, params=params, timeout=60,
                         headers={"Authorization": f"Bearer {get_token()}", "Accept-Encoding": "gzip"})
        if r.status_code == 429:
            time.sleep(3 * 2 ** i)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"{path} 重試 {retries} 次仍失敗（HTTP 429）")


if __name__ == "__main__":
    get_token()
    print("✔ 取得 access token 成功")
    lines = get("/v2/Rail/Metro/Line/TRTC")
    print(f"✔ 北捷路線 {len(lines)} 條：", [f"{x['LineID']} {x['LineName']['Zh_tw']}" for x in lines])
    sys.exit(0)
