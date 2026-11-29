import os, json, requests, datetime

# Credentials are read from environment variables; never log secret values.
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
API_KEY = os.getenv("UPSTOX_API_KEY")
API_SECRET = os.getenv("UPSTOX_API_SECRET")
REFRESH_TOKEN = os.getenv("UPSTOX_REFRESH_TOKEN")
USER_ID = os.getenv("UPSTOX_USER_ID")
PIN = os.getenv("UPSTOX_PIN")
OLD_TOKEN = os.getenv("UPSTOX_ACCESS_TOKEN")
REDIRECT_URI = os.getenv("UPSTOX_REDIRECT_URI", "http://127.0.0.1:8000")
CAPITAL = float(os.getenv("CAPITAL", "100000"))
MAX_TRADES = 3
RISK_PCT = 0.01
REWARD_PCT = 0.03

# Kept as planning metadata only. No broker order function exists in this agent.
LEVERAGE_INTRADAY = 5
MARGIN_NIFTY_PER_LOT = 12500
MARGIN_BANKNIFTY_PER_LOT = 15000
LOT_NIFTY = 25
LOT_BANKNIFTY = 15


def tg(msg):
    if not BOT_TOKEN or not CHAT_ID:
        print("Telegram not configured; message not sent.")
        return False
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": CHAT_ID, "text": msg}, timeout=15,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("ok") is not True:
            raise RuntimeError("Telegram rejected sendMessage")
        return True
    except Exception as exc:
        print(f"Telegram send failed: {type(exc).__name__}")
        return False


def get_token():
    if not all((REFRESH_TOKEN, API_KEY, API_SECRET)):
        return OLD_TOKEN
    try:
        response = requests.post(
            "https://api.upstox.com/v2/login/authorization/token",
            data={"refresh_token": REFRESH_TOKEN, "client_id": API_KEY,
                  "client_secret": API_SECRET, "redirect_uri": REDIRECT_URI,
                  "grant_type": "refresh_token"}, timeout=15,
        )
        response.raise_for_status()
        token = response.json().get("access_token")
        return token or OLD_TOKEN
    except Exception as exc:
        print(f"Upstox read-token refresh failed: {type(exc).__name__}")
        return OLD_TOKEN


def get_price(token):
    if not token:
        return None
    try:
        response = requests.get(
            "https://api.upstox.com/v2/market-quote/quotes?instrument_key=NSE_INDEX%7CNifty%2050",
            headers={"Authorization": f"Bearer {token}"}, timeout=15,
        )
        response.raise_for_status()
        payload = response.json()
        value = payload["data"]["NSE_INDEX:Nifty 50"]["last_price"]
        price = float(value)
        return price if price > 0 else None
    except (requests.RequestException, KeyError, TypeError, ValueError):
        return None


def lot_calc(capital):
    safe_nifty = int((capital // 3) // MARGIN_NIFTY_PER_LOT)
    safe_bank = int((capital // 3) // MARGIN_BANKNIFTY_PER_LOT)
    if capital <= 30000:
        safe_nifty = min(max(safe_nifty, 1), 1)
        safe_bank = min(max(safe_bank, 1), 1)
    if capital >= 100000:
        safe_nifty = min(safe_nifty, 3)
        safe_bank = min(safe_bank, 2)
    return safe_nifty, safe_bank


def potential_msg(capital):
    nifty_lot, bank_lot = lot_calc(capital)
    return f"""
CAPITAL PLANNING (NOT AN EXECUTABLE ORDER):
Capital: {int(capital)} | Indicative leverage assumption: {LEVERAGE_INTRADAY}x
Nifty: {nifty_lot} lot(s) | Bank Nifty: {bank_lot} lot(s)
Actual margin, lot size, instrument and broker limits must be verified before any future paper-trading module.
"""


def checklist(price):
    # Previous checklist hard-coded most indicators to True. Do not manufacture
    # confluence or a probability score until real indicator calculations exist.
    checks = {
        "Trend UP": False,
        "VWAP Above": False,
        "Volume 1.5x": False,
        "ORB Breakout": False,
        "FVG Retest": False,
        "RSI 50+": False,
        "ATR SL Possible": False,
    }
    return checks, 0, 0


def build_trades(price, passed, possibility):
    # Deliberately fail closed: strategy checks are not implemented/validated.
    # This prevents fabricated swing/options signals from being sent as trades.
    return [
        {"type": "INTRADAY", "side": "NO TRADE", "rank": 0,
         "poss": 0, "reason": "Validated indicator engine not implemented"},
        {"type": "SWING", "side": "NO TRADE", "rank": 0,
         "poss": 0, "reason": "Validated daily trend engine not implemented"},
        {"type": "OPTIONS", "side": "NO TRADE", "rank": 0,
         "poss": 0, "reason": "Options risk/greeks/chain validation not implemented"},
    ]


def main():
    now = datetime.datetime.now().strftime("%d-%m-%Y %I:%M %p")
    token = get_token()
    price = get_price(token)
    if price is None:
        tg(f"⚠️ MyAlgoBot {now}: Nifty quote unavailable. No signal generated.")
        print("Nifty quote unavailable; safely stopped without generating a signal.")
        return

    checks, passed, possibility = checklist(price)
    trades = build_trades(price, passed, possibility)
    msg = f"""🤖 MYALGOBOT RESEARCH STATUS - {now}
NIFTY: {price}
Validated checklist: {passed}/7

NO TRADE for Intraday, Swing and Options.
Reason: indicator/strategy validation is not yet implemented. Earlier hard-coded checklist flags and probability figures have been disabled.

Telegram YES/NO is acknowledgement only. This system is signal-only; no live order execution is available.
"""
    tg(msg)
    print(msg)


if __name__ == "__main__":
    main()
