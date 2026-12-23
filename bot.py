import os
import requests
import pandas as pd
from ta.momentum import RSIIndicator
from ta.trend import EMAIndicator

# GitHub Secrets থেকে গোপন তথ্য নেওয়া
API_KEY = os.environ.get("TWELVE_DATA_API_KEY")
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

# প্রয়োজনীয় তথ্য আছে কি না পরীক্ষা
if not API_KEY:
    raise Exception("TWELVE_DATA_API_KEY পাওয়া যায়নি")

if not BOT_TOKEN:
    raise Exception("BOT_TOKEN পাওয়া যায়নি")

if not CHAT_ID:
    raise Exception("CHAT_ID পাওয়া যায়নি")

# Twelve Data থেকে EUR/USD দাম নেওয়া
url = "https://api.twelvedata.com/time_series"

params = {
    "symbol": "EUR/USD",
    "interval": "1min",
    "outputsize": 100,
    "apikey": API_KEY
}

response = requests.get(url, params=params, timeout=30)
data = response.json()

# API থেকে Error এসেছে কি না পরীক্ষা
if "values" not in data:
    raise Exception(f"Twelve Data Error: {data}")

# দামগুলো সাজানো
df = pd.DataFrame(data["values"])

df["close"] = pd.to_numeric(df["close"])

df = df.sort_values("datetime").reset_index(drop=True)

# RSI এবং EMA হিসাব
df["RSI"] = RSIIndicator(
    close=df["close"],
    window=14
).rsi()

df["EMA"] = EMAIndicator(
    close=df["close"],
    window=20
).ema_indicator()

latest = df.iloc[-1]

price = latest["close"]
rsi = latest["RSI"]
ema = latest["EMA"]

# সিগন্যাল তৈরি
if rsi < 30 and price > ema:
    signal = "BUY"

elif rsi > 70 and price < ema:
    signal = "SELL"

else:
    signal = "WAIT"

# Telegram মেসেজ
message = (
    "EUR/USD 1 Minute Signal\n\n"
    f"Price: {price}\n"
    f"RSI: {rsi:.2f}\n"
    f"EMA: {ema:.5f}\n"
    f"Signal: {signal}"
)

print(message)

# শুধু BUY অথবা SELL হলে Telegram-এ পাঠাবে
if signal in ["BUY", "SELL"]:

    telegram_url = (
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    )

    telegram_response = requests.post(
        telegram_url,
        data={
            "chat_id": CHAT_ID,
            "text": message
        },
        timeout=30
    )

    telegram_response.raise_for_status()

    result = telegram_response.json()

    if not result.get("ok"):
        raise Exception(f"Telegram Error: {result}")

    print("Telegram message sent successfully")

else:
    print("বর্তমান সিগন্যাল WAIT। কোনো মেসেজ পাঠানো হয়নি।")
