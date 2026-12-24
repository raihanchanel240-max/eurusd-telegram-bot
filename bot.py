import os
import json
import time
import requests
import websocket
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
COOLDOWN_MINUTES = 8
WS_URL = f"wss://ws.twelvedata.com/v1/quotes/price?apikey={API_KEY}"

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

def send_telegram(message):
    response = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data={"chat_id": CHAT_ID, "text": message},
        timeout=20,
    )
    response.raise_for_status()
    if not response.json().get("ok"):
        raise RuntimeError("Telegram message send failed")

def load_history(symbol):
    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol": symbol,
            "interval": "1min",
            "outputsize": 100,
            "timezone": "UTC",
            "apikey": API_KEY,
        },
        timeout=25,
    )
    response.raise_for_status()
    data = response.json()
    if "values" not in data:
        raise RuntimeError(f"{symbol}: {data.get('message', data)}")
    df = pd.DataFrame(data["values"])
    df["datetime"] = pd.to_datetime(df["datetime"], utc=True)
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values("datetime")
    # Keep only completed historical minutes; live ticks build the current minute.
    current_minute_utc = datetime.now(ZoneInfo("UTC")).replace(second=0, microsecond=0)
    df = df[df["datetime"] < current_minute_utc]
    closes = df["close"].astype(float).tolist()
    if len(closes) < 25:
        raise RuntimeError(f"{symbol}: যথেষ্ট historical candle পাওয়া যায়নি")
    return closes[-100:]

history = {symbol: load_history(symbol) for symbol in SYMBOLS}
current_bars = {}
last_alert_minute = {}
last_sent = {}
subscribed = set()
last_heartbeat = time.monotonic()
last_status = time.monotonic()

print(f"Live provisional signal monitor started: {SESSION}")
print(f"Watching: {', '.join(SYMBOLS)}")
print("Entry target: next 1-minute candle. Signals are provisional, not guaranteed.")

while datetime.now(TZ) < session_end:
    ws = None
    try:
        ws = websocket.create_connection(WS_URL, timeout=12)
        ws.send(json.dumps({"action": "subscribe", "params": {"symbols": ",".join(SYMBOLS)}}))
        print("WebSocket connected; subscription requested.")

        while datetime.now(TZ) < session_end:
            now_mono = time.monotonic()
            if now_mono - last_heartbeat >= 10:
                ws.send(json.dumps({"action": "heartbeat"}))
                last_heartbeat = now_mono

            try:
                raw = ws.recv()
            except websocket.WebSocketTimeoutException:
                continue

            try:
                event = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue

            if event.get("event") == "subscribe-status":
                for item in event.get("success", []):
                    subscribed.add(item.get("symbol"))
                if event.get("fails"):
                    print("Subscription warnings:", event["fails"])
                print("Subscribed:", sorted(x for x in subscribed if x))
                continue

            if event.get("event") != "price":
                continue

            symbol = event.get("symbol")
            if symbol not in SYMBOLS:
                continue
            try:
                price = float(event["price"])
                tick_dt = datetime.fromtimestamp(float(event["timestamp"]), tz=ZoneInfo("UTC")).astimezone(TZ)
            except (KeyError, TypeError, ValueError):
                continue

            minute = tick_dt.replace(second=0, microsecond=0)
            bar = current_bars.get(symbol)
            if bar is None:
                current_bars[symbol] = {"minute": minute, "open": price, "high": price, "low": price, "close": price}
                bar = current_bars[symbol]
            elif minute > bar["minute"]:
                # The previous live minute is now complete; add its close to indicator history.
                history[symbol].append(bar["close"])
                history[symbol] = history[symbol][-100:]
                current_bars[symbol] = {"minute": minute, "open": price, "high": price, "low": price, "close": price}
                bar = current_bars[symbol]
            elif minute < bar["minute"]:
                # Ignore out-of-order ticks from an older minute.
                continue
            else:
                bar["high"] = max(bar["high"], price)
                bar["low"] = min(bar["low"], price)
                bar["close"] = price

            closes = history[symbol] + [price]
            series = pd.Series(closes, dtype="float64")
            ema9 = series.ewm(span=9, adjust=False).mean().iloc[-1]
            ema21 = series.ewm(span=21, adjust=False).mean().iloc[-1]
            rsi_value = RSIIndicator(close=series, window=14).rsi().iloc[-1]
            previous_close = history[symbol][-1]
            if pd.isna(rsi_value):
                continue

            direction = None
            if ema9 > ema21 and price > ema9 and 52 <= rsi_value <= 68 and price > previous_close:
                direction = "CALL"
            elif ema9 < ema21 and price < ema9 and 32 <= rsi_value <= 48 and price < previous_close:
                direction = "PUT"

            # Send only if there is enough time to read the alert before the next minute.
            entry_time = minute + timedelta(minutes=1)
            seconds_left = (entry_time - tick_dt).total_seconds()
            already_alerted = last_alert_minute.get(symbol) == minute
            last_time = last_sent.get(symbol)
            cooldown_ok = last_time is None or tick_dt - last_time >= timedelta(minutes=COOLDOWN_MINUTES)

            if direction and not already_alerted and cooldown_ok and seconds_left >= 10:
                message = (
                    "সম্ভাব্য REAL MARKET SIGNAL\n\n"
                    f"Market: {symbol}\n"
                    f"Direction: {direction}\n"
                    f"Signal time: {tick_dt:%d-%m-%Y %I:%M:%S %p}\n"
                    f"সম্ভাব্য entry: {entry_time:%I:%M:%S %p} (পরের ১-মিনিট candle)\n"
                    "Expiry: 1 minute\n"
                    f"Live price: {price}\n"
                    f"RSI: {rsi_value:.2f}\n"
                    f"EMA 9: {ema9:.5f}\n"
                    f"EMA 21: {ema21:.5f}\n\n"
                    "এটি আগাম/সম্ভাব্য সিগন্যাল—নিশ্চিত পূর্বাভাস নয়। "
                    "Quotex-এর দাম Twelve Data থেকে আলাদা হতে পারে। আগে Demo-তে যাচাই করুন।"
                )
                send_telegram(message)
                last_alert_minute[symbol] = minute
                last_sent[symbol] = tick_dt
                print(f"{symbol}: provisional {direction} sent for {entry_time:%H:%M:%S}")

            if time.monotonic() - last_status >= 60:
                print(f"Live ticks active: {symbol} {price} at {tick_dt:%H:%M:%S}")
                last_status = time.monotonic()

    except Exception as exc:
        print(f"WebSocket connection error: {exc}. Reconnecting in 5 seconds.")
        time.sleep(5)
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

print(f"{SESSION} session finished.")
