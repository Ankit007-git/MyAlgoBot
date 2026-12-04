"""Telegram approval bridge for PROJECT TITAN.

YES must be sent as a reply to the exact signal message. The bot asks the
Brain API to prepare a one-use Upstox review handoff; it never places orders.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin

import requests

TELEGRAM_API = "https://api.telegram.org"
SIGNAL_ID_RE = re.compile(r"^Signal ID:\\s*([A-Za-z0-9._:-]+)\\s*$", re.MULTILINE)
SIGNAL_VERSION_RE = re.compile(r"^Version:\\s*(\\d+)\\s*$", re.MULTILINE)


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


def signal_reference_from_reply(message: dict[str, Any]) -> tuple[str, int] | None:
    """Extract signal ID/version only from the exact replied-to TITAN message."""
    replied = message.get("reply_to_message") or {}
    original = replied.get("text")
    if not isinstance(original, str):
        return None
    signal_id = SIGNAL_ID_RE.search(original)
    version = SIGNAL_VERSION_RE.search(original)
    if not signal_id or not version:
        return None
    return signal_id.group(1), int(version.group(1))


class TelegramSignalBot:
    def __init__(self, token: str, chat_id: str, allowed_user_ids: set[int],
                 session: Any = requests, poll_interval: int = 3,
                 sleep: Callable[[float], None] = time.sleep,
                 state_file: str | Path = ".telegram_update_offset",
                 brain_api_url: str | None = None,
                 titan_control_token: str | None = None,
                 brain_session: Any = requests):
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
        self.brain_api_url = (brain_api_url or "").rstrip("/")
        self.titan_control_token = titan_control_token or ""
        self.brain_session = brain_session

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

    def _prepare_signal(self, signal_id: str, signal_version: int) -> str:
        if not self.brain_api_url or not self.titan_control_token:
            return "Approval service is not configured. No order was prepared or placed."
        response = self.brain_session.post(
            f"{self.brain_api_url}/execution/approve",
            headers={"X-Titan-Control-Token": self.titan_control_token},
            json={
                "approval_text": "YES",
                "signal_id": signal_id,
                "signal_version": signal_version,
            },
            timeout=20,
        )
        try:
            response.raise_for_status()
        except requests.HTTPError:
            try:
                detail = response.json().get("detail", "signal revalidation failed")
            except Exception:
                detail = "signal revalidation failed"
            return f"Approval rejected: {detail}. No order was prepared or placed."
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("status") != "PREPARED_FOR_MANUAL_REVIEW":
            raise RuntimeError("Brain returned an invalid approval response; no order was prepared.")
        handoff = payload.get("handoff_url")
        if not isinstance(handoff, str) or not handoff:
            raise RuntimeError("Brain response has no Upstox handoff link; no order was prepared.")
        full_url = urljoin(self.brain_api_url + "/", handoff)
        return (
            f"YES approved for signal {signal_id} v{signal_version}. "
            f"Order is prepared for review only: {full_url}\n"
            "Open the link, review in Upstox, then manually click Place Order. "
            "TITAN has not placed an order; SL/TP are not active broker orders."
        )

    def handle_update(self, update: dict[str, Any]) -> str | None:
        update_id = update.get("update_id")
        if not isinstance(update_id, int):
            return None
        if self.offset is not None and update_id < self.offset:
            return None
        if update_id < 0:
            return None
        next_offset = update_id + 1

        if not is_authorized(update, self.chat_id, self.allowed_user_ids):
            self.offset = next_offset
            self._save_offset()
            return None

        message = update.get("message") or update.get("edited_message") or {}
        command = (message.get("text") or "").strip().upper()
        if command == "YES":
            reference = signal_reference_from_reply(message)
            if reference is None:
                reply = "Reply YES directly to the exact TITAN signal message. No order was prepared or placed."
            else:
                reply = self._prepare_signal(*reference)
        elif command == "NO":
            reply = "NO received. Signal rejected; no order has been or will be placed."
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
        self.send("PROJECT TITAN approval bot is online. Reply YES to an exact signal message to prepare an Upstox review; you must manually place the order.")
        while True:
            try:
                self.run_once()
            except requests.RequestException as exc:
                print(f"Telegram/Brain network error: {exc}")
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
        brain_api_url=os.getenv("TITAN_BRAIN_API_URL"),
        titan_control_token=os.getenv("TITAN_CONTROL_TOKEN"),
    )
    bot.run_forever()


if __name__ == "__main__":
    main()
