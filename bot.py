import os
import requests
import pandas as pd
from ta.momentum import RSIIndicator
from ta.trend import EMAIndicator

API_KEY = os.environ["TWELVE_DATA_API_KEY"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

url = "https://api.twelvedata.com/time_series"

params = {
    "symbol": "EUR/USD",
    "interval": "1min",
    "outputsize": 100,
    "apikey": API_KEY
}

data = requests.get(url, params=params).json()

if "values" not in data:
    print(data)
    raise Exception("দাম পাওয়া যায়নি")

df = pd.DataFrame(data["values"])
df["close"] = pd.to_numeric(df["close"])

df = df.sort_values("datetime")

df["RSI"] = RSIIndicator(df["close"], window=14).rsi()
df["EMA"] = EMAIndicator(df["close"], window=20).ema_indicator()

latest = df.iloc[-1]

if latest["RSI"] < 30 and latest["close"] > latest["EMA"]:
    signal = "BUY"
elif latest["RSI"] > 70 and latest["close"] < latest["EMA"]:
    signal = "SELL"
else:
    signal = "WAIT"

message = (
    f"EUR/USD 1 মিনিট\n"
    f"দাম: {latest['close']}\n"
    f"RSI: {latest['RSI']:.2f}\n"
    f"EMA: {latest['EMA']:.5f}\n"
    f"সিগন্যাল: {signal}"
)

if signal in ["BUY", "SELL"]:
    requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data={"chat_id": CHAT_ID, "text": message}
    )

print(message)
