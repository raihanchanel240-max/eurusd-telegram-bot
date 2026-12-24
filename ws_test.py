import os
import json
import time
import websocket
import requests

API_KEY = os.environ["TWELVE_DATA_API_KEY"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
SYMBOLS = "EUR/USD,GBP/USD"

ws = websocket.create_connection(
    f"wss://ws.twelvedata.com/v1/quotes/price?apikey={API_KEY}",
    timeout=5,
)
ws.send(json.dumps({"action": "subscribe", "params": {"symbols": SYMBOLS}}))

deadline = time.time() + 35
subscribed = set()
prices = []
failures = []

while time.time() < deadline:
    try:
        raw = ws.recv()
    except websocket.WebSocketTimeoutException:
        continue
    except Exception as exc:
        failures.append(str(exc))
        break

    try:
        event = json.loads(raw)
    except Exception:
        continue

    if event.get("event") == "subscribe-status":
        subscribed.update(x.get("symbol", "") for x in event.get("success", []))
        failures.extend(str(x) for x in event.get("fails", []))
    elif event.get("event") == "price":
        prices.append(event)

ws.close()

if not subscribed:
    raise RuntimeError(
        "কোনো symbol subscribe হয়নি। আপনার Twelve Data plan-এ এই pair-এর "
        "WebSocket access নাও থাকতে পারে। Details: " + "; ".join(failures)
    )
if not prices:
    raise RuntimeError(
        "Subscribe হয়েছে, কিন্তু ৩৫ সেকেন্ডে live price tick আসেনি। "
        "Subscribed: " + ", ".join(sorted(subscribed))
    )

summary = (
    "LIVE DATA TEST PASSED\n"
    "Subscribed: " + ", ".join(sorted(subscribed)) + "\n"
    "Ticks received: " + str(len(prices))
)
response = requests.post(
    f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
    data={"chat_id": CHAT_ID, "text": summary},
    timeout=20,
)
response.raise_for_status()
if not response.json().get("ok"):
    raise RuntimeError("Telegram test message failed")
print(summary)
