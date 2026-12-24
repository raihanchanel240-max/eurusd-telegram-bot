
import os
import requests
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo
from ta.momentum import RSIIndicator
from ta.trend import EMAIndicator

API_KEY = os.environ.get("TWELVE_DATA_API_KEY")
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

if not API_KEY or not BOT_TOKEN or not CHAT_ID:
    raise Exception("GitHub Secrets পাওয়া যায়নি")

url = "https://api.twelvedata.com/time_series"

params = {
    "symbol": "EUR/USD",
    "interval": "1min",
    "outputsize": 100,
    "timezone": "Asia/Dhaka",
    "apikey": API_KEY
}

response = requests.get(url, params=params, timeout=30)
data = response.json()

if "values" not in data:
    raise Exception(f"Twelve Data Error: {data}")

df = pd.DataFrame(data["values"])
df["close"] = pd.to_numeric(df["close"])
df = df.sort_values("datetime").reset_index(drop=True)

df["RSI"] = RSIIndicator(
    close=df["close"], window=14
).rsi()

df["EMA"] = EMAIndicator(
    close=df["close"], window=20
).ema_indicator()

latest = df.iloc[-1]

price = latest["close"]
rsi = latest["RSI"]
ema = latest["EMA"]
candle_time = latest["datetime"]

now_bd = datetime.now(
    ZoneInfo("Asia/Dhaka")
).strftime("%d-%m-%Y %I:%M:%S %p")

if rsi < 30 and price > ema:
    signal = "BUY"
elif rsi > 70 and price < ema:
    signal = "SELL"
else:
    signal = "WAIT"

message = (
    "EUR/USD 1 Minute Signal\n\n"
    f"Bangladesh Time: {now_bd}\n"
    f"Candle Time: {candle_time}\n"
    f"Price: {price}\n"
    f"RSI: {rsi:.2f}\n"
    f"EMA: {ema:.5f}\n"
    f"Signal: {signal}"
)

print(message)

if signal in ["BUY", "SELL"]:
    telegram_url = (
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    )

    result = requests.post(
        telegram_url,
        data={"chat_id": CHAT_ID, "text": message},
        timeout=30
    )

    result.raise_for_status()

    if not result.json().get("ok"):
        raise Exception("Telegram message পাঠানো যায়নি")

    print("Telegram message sent successfully")

else:
    print("WAIT: এখনো BUY/SELL-এর শর্ত মেলেনি।")
