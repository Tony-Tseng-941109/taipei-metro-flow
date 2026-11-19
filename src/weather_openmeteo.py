"""台北逐時天氣（Open-Meteo 歷史資料 API，免金鑰）：氣溫、降雨量。

來源：https://archive-api.open-meteo.com （ERA5 再分析資料，格點約 9～25 km，代表「台北市區附近」的天氣，非單一測站）
用法：.venv\\Scripts\\python.exe src/weather_openmeteo.py
輸出：data/raw/weather/openmeteo_taipei.json（原始）、data/processed/weather_hourly.csv（date, hour, temp, precip）
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).absolute().parent.parent
RAW = ROOT / "data" / "raw" / "weather" / "openmeteo_taipei.json"
OUT = ROOT / "data" / "processed" / "weather_hourly.csv"
API = "https://archive-api.open-meteo.com/v1/archive"
LAT, LON = 25.05, 121.53            # 台北市中心（與網站地圖中心相同）
START, END = "2017-01-01", "2026-09-30"


def main() -> int:
    RAW.parent.mkdir(parents=True, exist_ok=True)
    if not RAW.exists():
        params = {"latitude": LAT, "longitude": LON, "start_date": START, "end_date": END,
                  "hourly": "temperature_2m,precipitation", "timezone": "Asia/Taipei"}
        resp = requests.get(API, params=params, timeout=120)
        resp.raise_for_status()
        RAW.write_text(resp.text, encoding="utf-8")
    h = json.loads(RAW.read_text(encoding="utf-8"))["hourly"]
    df = pd.DataFrame({"time": pd.to_datetime(h["time"]), "temp": h["temperature_2m"], "precip": h["precipitation"]})
    df["date"] = df["time"].dt.date
    df["hour"] = df["time"].dt.hour
    df = df[["date", "hour", "temp", "precip"]]
    df.to_csv(OUT, index=False, encoding="utf-8")
    print(f"{len(df):,} 筆（{df['date'].min()}～{df['date'].max()}），缺值：氣溫 {df['temp'].isna().sum()}、雨量 {df['precip'].isna().sum()}")
    print(f"氣溫 {df['temp'].min()}～{df['temp'].max()} °C；最大時雨量 {df['precip'].max()} mm")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
