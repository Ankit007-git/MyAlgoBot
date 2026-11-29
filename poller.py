"""MyAlgoBot Telegram listener — acknowledgement only; never places orders."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import requests
from body.telegram_commands import handle_update

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ALLOWED_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
POLL_TIMEOUT = 20
STATE_FILE = Path(os.getenv("POLL_STATE_FILE", "poller_state.json"))
MAX_PROCESSED_IDS = 5000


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
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        description = payload.get("description", "unknown Telegram API error") if isinstance(payload, dict) else "invalid Telegram response"
        raise RuntimeError(f"Telegram sendMessage rejected: {description}")
    return payload


def get_telegram_updates(offset=None, session=requests):
    params = {"timeout": POLL_TIMEOUT, "allowed_updates": ["message"]}
    if offset is not None:
        params["offset"] = offset
    response = session.get(telegram_api("getUpdates"), params=params, timeout=POLL_TIMEOUT + 10)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        description = payload.get("description", "unknown Telegram API error") if isinstance(payload, dict) else "invalid Telegram response"
        if "webhook" in description.lower():
            raise RuntimeError("Telegram webhook is configured; getUpdates polling cannot run until webhook is removed.")
        raise RuntimeError(f"Telegram getUpdates rejected: {description}")
    result = payload.get("result", [])
    if not isinstance(result, list):
        raise RuntimeError("Telegram getUpdates returned an invalid result list")
    return result


def load_state(path=STATE_FILE):
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("state must be a JSON object")
    except FileNotFoundError:
        state = {}
    except (OSError, ValueError, json.JSONDecodeError):
        print("Warning: poller state could not be read; starting with empty checkpoint.", file=sys.stderr)
        state = {}
    offset = state.get("offset")
    state["offset"] = offset if isinstance(offset, int) and offset >= 0 else None
    ids = state.get("processed_update_ids", [])
    if not isinstance(ids, list):
        ids = []
    state["processed_update_ids"] = [
        value for value in ids if isinstance(value, int) and value >= 0
    ][-MAX_PROCESSED_IDS:]
    return state


def save_state(state, path=STATE_FILE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(state, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)


def process_update(update, state, *, sender=send_telegram, state_path=STATE_FILE):
    """Handle each Telegram update at most once using a persisted update ID.

    The update is checkpointed before attempting its reply. This deliberately
    prefers duplicate prevention over retrying an acknowledgement whose network
    outcome is uncertain; Telegram sendMessage does not provide idempotency keys.
    """
    update_id = update.get("update_id")
    if not isinstance(update_id, int):
        return "invalid"

    processed = set(state.get("processed_update_ids", []))
    if update_id in processed:
        return "duplicate"

    # Checkpoint first: duplicate YES/NO updates cannot trigger a second reply,
    # including after a restart when the state file/cache is restored.
    processed.add(update_id)
    state["processed_update_ids"] = sorted(processed)[-MAX_PROCESSED_IDS:]
    state["offset"] = max(state.get("offset") or 0, update_id + 1)
    save_state(state, state_path)

    message = update.get("message") or update.get("edited_message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    reply = handle_update(update, ALLOWED_CHAT_ID)
    if reply is None:
        expected = str(ALLOWED_CHAT_ID or "")
        if not expected or str(chat_id) != expected:
            return "unauthorized"
        return "ignored"

    sender(chat_id, reply)
    print(f"Handled Telegram update_id={update_id}")
    command = str(message.get("text") or "").strip().upper()
    return "approved_acknowledged" if command == "YES" else "rejected_acknowledged" if command == "NO" else "help_acknowledged"


def process_updates(updates, state, *, sender=send_telegram, state_path=STATE_FILE):
    statuses = []
    for update in updates:
        statuses.append(process_update(update, state, sender=sender, state_path=state_path))
    return statuses


def main():
    if not BOT_TOKEN or not ALLOWED_CHAT_ID:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in repository secrets.")
    state = load_state()
    if not STATE_FILE.exists():
        save_state(state)
    send_telegram(ALLOWED_CHAT_ID, "🟢 MyAlgoBot Telegram listener online. Send /start for help. YES/NO only acknowledge or dismiss signals; no broker orders are possible.")
    print("Telegram listener started in signal-only mode.")
    while True:
        try:
            updates = get_telegram_updates(state["offset"])
            statuses = process_updates(updates, state)
            for status in statuses:
                print(f"Telegram update: {status}")
            if not updates:
                time.sleep(1)
        except requests.RequestException as exc:
            print(f"Telegram network/API request failed: {exc}", file=sys.stderr)
            time.sleep(5)
        except Exception as exc:
            print(f"Listener error: {exc}", file=sys.stderr)
            time.sleep(5)


if __name__ == "__main__":
    main()
