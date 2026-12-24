import os
import time
import requests
import pandas as pd
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from ta.momentum import RSIIndicator

API_KEY = os.environ.get("TWELVE_DATA_API_KEY")
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
SESSION = os.environ.get("SESSION", "morning")

if not API_KEY or not BOT_TOKEN or not CHAT_ID:
    raise RuntimeError("GitHub Secrets পাওয়া যায়নি। Secret-এর নাম পরীক্ষা করুন।")

TZ = ZoneInfo("Asia/Dhaka")
SESSIONS = {
    "morning": (7, 0, 11, 0),
    "afternoon": (14, 0, 15, 30),
    "night": (19, 0, 22, 0),
}
SYMBOLS = ["EUR/USD", "GBP/USD"]
POLL_SECONDS = 30
MAX_CANDLE_AGE_SECONDS = 90
COOLDOWN_MINUTES = 8

if SESSION not in SESSIONS:
    raise RuntimeError(f"Unknown session: {SESSION}")

start_h, start_m, end_h, end_m = SESSIONS[SESSION]
now = datetime.now(TZ)
session_start = now.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
session_end = now.replace(hour=end_h, minute=end_m, second=0, microsecond=0)

if now >= session_end:
    print(f"{SESSION} session has ended. Nothing to do.")
    raise SystemExit(0)

if now < session_start:
    wait_seconds = (session_start - now).total_seconds()
    print(f"Waiting until session starts: {session_start:%I:%M %p}")
    time.sleep(wait_seconds)

last_sent = {}
last_signal_candle = {}

def get_signal(symbol):
    url = "https://api.twelvedata.com/time_series"
    params = {
        "symbol": symbol,
        "interval": "1min",
        "outputsize": 100,
        "timezone": "Asia/Dhaka",
        "apikey": API_KEY,
    }
    response = requests.get(url, params=params, timeout=30)
    response.raise_for_status()
    data = response.json()

    if "values" not in data:
        raise RuntimeError(f"{symbol}: {data.get('message', data)}")

    df = pd.DataFrame(data["values"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values("datetime").reset_index(drop=True)

    if len(df) < 30:
        raise RuntimeError(f"{symbol}: পর্যাপ্ত candle data পাওয়া যায়নি")

    df["EMA9"] = df["close"].ewm(span=9, adjust=False).mean()
    df["EMA21"] = df["close"].ewm(span=21, adjust=False).mean()
    df["RSI"] = RSIIndicator(close=df["close"], window=14).rsi()

    latest = df.iloc[-1]
    previous = df.iloc[-2]

    candle_dt = datetime.strptime(
        str(latest["datetime"]), "%Y-%m-%d %H:%M:%S"
    ).replace(tzinfo=TZ)
    candle_age = (datetime.now(TZ) - candle_dt).total_seconds()
    if candle_age < 0 or candle_age > MAX_CANDLE_AGE_SECONDS:
        print(
            f"{symbol}: পুরোনো candle বাদ — "
            f"candle={candle_dt:%H:%M:%S}, age={candle_age:.0f}s"
        )
        return None

    price = float(latest["close"])
    ema9 = float(latest["EMA9"])
    ema21 = float(latest["EMA21"])
    rsi = float(latest["RSI"])

    if pd.isna(rsi):
        return None

    # Trend-following conditions; signals are indicative, not guarantees.
    if ema9 > ema21 and price > ema9 and 52 <= rsi <= 68 and price > float(previous["close"]):
        direction = "CALL"
    elif ema9 < ema21 and price < ema9 and 32 <= rsi <= 48 and price < float(previous["close"]):
        direction = "PUT"
    else:
        direction = None

    return {
        "direction": direction,
        "price": price,
        "rsi": rsi,
        "ema9": ema9,
        "ema21": ema21,
        "candle_time": str(latest["datetime"]),
    }

def send_telegram(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    response = requests.post(
        url,
        data={"chat_id": CHAT_ID, "text": message},
        timeout=30,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError(f"Telegram error: {result}")

print(f"Forex signal monitor started: {SESSION}")
print(f"Bangladesh session ends at {session_end:%I:%M %p}")
print(f"Watching: {', '.join(SYMBOLS)}")
print("Polling every 30 seconds. Stale candles are rejected; Telegram receives CALL/PUT only.")

while datetime.now(TZ) < session_end:
    cycle_start = time.monotonic()
    now = datetime.now(TZ)

    for symbol in SYMBOLS:
        try:
            result = get_signal(symbol)
            if result is None:
                print(f"{symbol}: indicator data not ready")
                continue

            direction = result["direction"]
            candle_key = result["candle_time"]
            if last_signal_candle.get(symbol) == candle_key:
                print(f"{symbol}: এই candle-এ আগেই পরীক্ষা হয়েছে; duplicate বাদ।")
                continue
            last_signal_candle[symbol] = candle_key
            print(
                f"{now:%Y-%m-%d %I:%M:%S %p} | {symbol} | "
                f"Price={result['price']} RSI={result['rsi']:.2f} "
                f"EMA9={result['ema9']:.5f} EMA21={result['ema21']:.5f} "
                f"Signal={direction or 'WAIT'}"
            )

            previous_sent = last_sent.get(symbol)
            cooldown_ok = (
                previous_sent is None
                or now - previous_sent >= timedelta(minutes=COOLDOWN_MINUTES)
            )

            if direction and cooldown_ok:
                entry_time = datetime.now(TZ) + timedelta(minutes=2)
                message = (
                    "REAL FOREX — DEMO SIGNAL\n\n"
                    f"Market: {symbol}\n"
                    f"Direction: {direction}\n"
                    f"Signal time: {datetime.now(TZ):%d-%m-%Y %I:%M:%S %p}\n"
                    f"Planned entry: {entry_time:%I:%M:%S %p} (about 2 minutes later)\n"
                    "Expiry: 1 minute\n"
                    f"Price: {result['price']}\n"
                    f"RSI: {result['rsi']:.2f}\n"
                    f"EMA 9: {result['ema9']:.5f}\n"
                    f"EMA 21: {result['ema21']:.5f}\n"
                    f"Data candle: {result['candle_time']}\n\n"
                    "সতর্কতা: এটি পরীক্ষামূলক ইন্ডিকেটর সিগন্যাল, লাভের নিশ্চয়তা নয়। "
                    "আগে ডেমোতে যাচাই করুন।"
                )
                send_telegram(message)
                last_sent[symbol] = datetime.now(TZ)
                print(f"{symbol}: Telegram signal sent.")

        except Exception as exc:
            print(f"{symbol}: ERROR: {exc}")

    elapsed = time.monotonic() - cycle_start
    sleep_for = max(5, POLL_SECONDS - elapsed)
    if datetime.now(TZ) + timedelta(seconds=sleep_for) < session_end:
        time.sleep(sleep_for)

print(f"{SESSION} session finished.")
