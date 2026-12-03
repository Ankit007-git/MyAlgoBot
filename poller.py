"""Signal-only Telegram acknowledgement bot.

This module deliberately has no broker client, access token handling, or order API.
Telegram YES/NO replies are acknowledgements only; execution remains manual.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable

import requests

TELEGRAM_API = "https://api.telegram.org"


def parse_allowed_user_ids(raw: str | None) -> set[int]:
    """Parse the explicit Telegram user allow-list; fail closed on bad entries."""
    if not raw:
        return set()
    try:
        return {int(item.strip()) for item in raw.split(",") if item.strip()}
    except ValueError as exc:
        raise ValueError("TELEGRAM_ALLOWED_USER_IDS must be comma-separated numeric Telegram user IDs") from exc


def is_authorized(update: dict[str, Any], expected_chat_id: str | None,
                  allowed_user_ids: set[int]) -> bool:
    message = update.get("message") or update.get("edited_message") or {}
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    if not expected_chat_id or not allowed_user_ids:
        return False
    return (str(chat.get("id", "")) == str(expected_chat_id)
            and sender.get("id") in allowed_user_ids)


class TelegramSignalBot:
    def __init__(self, token: str, chat_id: str, allowed_user_ids: set[int],
                 session: Any = requests, poll_interval: int = 3,
                 sleep: Callable[[float], None] = time.sleep,
                 state_file: str | Path = ".telegram_update_offset"):
        if not token or not chat_id or not allowed_user_ids:
            raise ValueError("TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID and TELEGRAM_ALLOWED_USER_IDS are required")
        self.token = token
        self.chat_id = str(chat_id)
        self.allowed_user_ids = set(allowed_user_ids)
        self.session = session
        self.poll_interval = poll_interval
        self.sleep = sleep
        self.state_file = Path(state_file)
        self.offset: int | None = self._load_offset()

    def _load_offset(self) -> int | None:
        try:
            value = self.state_file.read_text(encoding="utf-8").strip()
            return int(value) if value else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Cannot safely read Telegram update offset: {exc}") from exc

    def _save_offset(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_file.with_suffix(self.state_file.suffix + ".tmp")
        temporary.write_text(str(self.offset), encoding="utf-8")
        temporary.replace(self.state_file)

    @property
    def api(self) -> str:
        return f"{TELEGRAM_API}/bot{self.token}"

    def send(self, message: str) -> bool:
        response = self.session.post(
            f"{self.api}/sendMessage",
            json={"chat_id": self.chat_id, "text": message},
            timeout=15,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            description = payload.get("description", "invalid Telegram response") if isinstance(payload, dict) else "invalid Telegram response"
            raise RuntimeError(f"Telegram sendMessage rejected: {description}")
        return True

    def get_updates(self) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"timeout": 10}
        if self.offset is not None:
            params["offset"] = self.offset
        response = self.session.get(f"{self.api}/getUpdates", params=params, timeout=15)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            description = payload.get("description", "invalid Telegram response") if isinstance(payload, dict) else "invalid Telegram response"
            raise RuntimeError(f"Telegram getUpdates rejected: {description}")
        result = payload.get("result")
        if not isinstance(result, list):
            raise RuntimeError("Telegram getUpdates returned a malformed result")
        return result

    def handle_update(self, update: dict[str, Any]) -> str | None:
        update_id = update.get("update_id")
        if not isinstance(update_id, int):
            return None
        # Advance offset exactly once per update, including unauthorized updates.
        if self.offset is not None and update_id < self.offset:
            return None
        # Telegram update IDs must be non-negative integers; reject malformed data.
        if update_id < 0:
            return None
        next_offset = update_id + 1

        # Unauthorized and irrelevant updates can be safely skipped.
        # For YES/NO, persist the offset only after Telegram confirms the reply;
        # otherwise the update remains retryable after a transient send failure.
        if not is_authorized(update, self.chat_id, self.allowed_user_ids):
            self.offset = next_offset
            self._save_offset()
            return None

        message = update.get("message") or update.get("edited_message") or {}
        command = (message.get("text") or "").strip().upper()
        if command == "YES":
            reply = ("YES received. This is acknowledgement only. "
                     "No order will be placed; execute manually after your own checks.")
        elif command == "NO":
            reply = "NO received. Acknowledgement recorded; no order has been or will be placed."
        else:
            self.offset = next_offset
            self._save_offset()
            return None
        self.send(reply)
        self.offset = next_offset
        self._save_offset()
        return reply

    def run_once(self) -> int:
        processed = 0
        for update in self.get_updates():
            self.handle_update(update)
            processed += 1
        return processed

    def run_forever(self) -> None:
        self.send("Signal-only Telegram bot is online. YES/NO are acknowledgements only; all trading is manual.")
        while True:
            try:
                self.run_once()
            except requests.RequestException as exc:
                print(f"Telegram network error: {exc}")
            except Exception as exc:
                print(f"Telegram polling error: {exc}")
            self.sleep(self.poll_interval)


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    allowed = parse_allowed_user_ids(os.getenv("TELEGRAM_ALLOWED_USER_IDS"))
    state_file = os.getenv("TELEGRAM_UPDATE_OFFSET_FILE", ".telegram_update_offset")
    bot = TelegramSignalBot(
        token or "", chat_id or "", allowed,
        state_file=state_file,
    )
    bot.run_forever()


if __name__ == "__main__":
    main()
