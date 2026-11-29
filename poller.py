"""MyAlgoBot Telegram listener — signal acknowledgement only; never places orders."""
import os
import sys
import time
import requests
from body.telegram_commands import handle_update

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ALLOWED_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
POLL_TIMEOUT = 20


def telegram_api(method):
    if not BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
    return f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"


def send_telegram(chat_id, message, session=requests):
    response = session.post(telegram_api("sendMessage"), json={
        "chat_id": str(chat_id), "text": message
    }, timeout=15)
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram sendMessage rejected: {payload.get('description', payload)}")
    return payload


def get_telegram_updates(offset=None, session=requests):
    params = {"timeout": POLL_TIMEOUT, "allowed_updates": ["message"]}
    if offset is not None:
        params["offset"] = offset
    response = session.get(telegram_api("getUpdates"), params=params, timeout=POLL_TIMEOUT + 10)
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        description = payload.get("description", "unknown Telegram API error")
        if "webhook" in description.lower():
            raise RuntimeError("Telegram webhook is configured; getUpdates polling cannot run until webhook is removed.")
        raise RuntimeError(f"Telegram getUpdates rejected: {description}")
    return payload.get("result", [])


def process_update(update):
    reply = handle_update(update, ALLOWED_CHAT_ID)
    if reply is None:
        return False
    message = update.get("message") or update.get("edited_message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    send_telegram(chat_id, reply)
    print(f"Handled Telegram update_id={update.get('update_id')}")
    return True


def process_updates(updates, offset=None):
    """Process a batch and return the next offset only after every update succeeds.

    If handling/replying raises, the caller keeps its previous offset and Telegram
    can redeliver the batch. This favors at-least-once handling over silently
    dropping a user's command; a previously replied command may be repeated.
    """
    next_offset = offset
    for update in updates:
        # Do not acknowledge this update to Telegram until its handling succeeds.
        process_update(update)
        update_id = update.get("update_id")
        if update_id is not None:
            next_offset = max(next_offset or 0, update_id + 1)
    return next_offset


def main():
    if not BOT_TOKEN or not ALLOWED_CHAT_ID:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in repository secrets.")
    send_telegram(ALLOWED_CHAT_ID, "🟢 MyAlgoBot Telegram listener online. Send /start for help. Signal-only mode; no broker orders.")
    offset = None
    while True:
        try:
            updates = get_telegram_updates(offset)
            offset = process_updates(updates, offset)
        except requests.RequestException as exc:
            print(f"Telegram network/API request failed: {exc}", file=sys.stderr)
            time.sleep(5)
        except Exception as exc:
            print(f"Listener error: {exc}", file=sys.stderr)
            time.sleep(5)


if __name__ == "__main__":
    main()
