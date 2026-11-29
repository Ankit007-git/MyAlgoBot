import pytest
import requests
from pathlib import Path
from unittest.mock import Mock

import poller


class FakeResponse:
    def __init__(self, payload=None, error=None):
        self._payload = payload if payload is not None else {"ok": True, "result": []}
        self._error = error
    def raise_for_status(self):
        if self._error:
            raise self._error
    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, post_response=None, get_response=None):
        self.sent = []
        self.requested = []
        self.post_response = post_response or FakeResponse({"ok": True, "result": {"message_id": 1}})
        self.get_response = get_response or FakeResponse({"ok": True, "result": []})
    def post(self, url, json, timeout):
        self.sent.append((url, json, timeout))
        return self.post_response
    def get(self, url, params, timeout):
        self.requested.append((url, params, timeout))
        return self.get_response


def update(update_id=7, text="YES", chat_id=123):
    return {"update_id": update_id, "message": {"text": text, "chat": {"id": chat_id}}}


def test_yes_acknowledged_without_broker_execution(monkeypatch, tmp_path):
    monkeypatch.setattr(poller, "ALLOWED_CHAT_ID", "123")
    sent = []
    state = poller.load_state(tmp_path / "state.json")
    result = poller.process_update(update(), state, sender=lambda chat, msg: sent.append((chat, msg)), state_path=tmp_path / "state.json")
    assert result == "approved_acknowledged"
    assert sent[0][0] == 123
    assert "YES received" in sent[0][1]
    assert "no broker order" in sent[0][1]


def test_no_acknowledged(monkeypatch, tmp_path):
    monkeypatch.setattr(poller, "ALLOWED_CHAT_ID", "123")
    sent = []
    state = {}
    result = poller.process_update(update(text=" no "), state, sender=lambda chat, msg: sent.append(msg), state_path=tmp_path / "state.json")
    assert result == "rejected_acknowledged"
    assert "NO received" in sent[0]


def test_unauthorized_chat_never_gets_reply(monkeypatch, tmp_path):
    monkeypatch.setattr(poller, "ALLOWED_CHAT_ID", "123")
    sender = Mock()
    result = poller.process_update(update(chat_id=999), {}, sender=sender, state_path=tmp_path / "state.json")
    assert result == "unauthorized"
    sender.assert_not_called()


def test_duplicate_update_is_suppressed_in_same_process(monkeypatch, tmp_path):
    monkeypatch.setattr(poller, "ALLOWED_CHAT_ID", "123")
    sender = Mock()
    state = {}
    path = tmp_path / "state.json"
    assert poller.process_update(update(), state, sender=sender, state_path=path) == "approved_acknowledged"
    assert poller.process_update(update(), state, sender=sender, state_path=path) == "duplicate"
    sender.assert_called_once()


def test_duplicate_update_is_suppressed_after_restart(monkeypatch, tmp_path):
    monkeypatch.setattr(poller, "ALLOWED_CHAT_ID", "123")
    sender = Mock()
    path = tmp_path / "state.json"
    first_state = {}
    poller.process_update(update(update_id=88), first_state, sender=sender, state_path=path)
    restored_state = poller.load_state(path)
    assert poller.process_update(update(update_id=88), restored_state, sender=sender, state_path=path) == "duplicate"
    sender.assert_called_once()


def test_state_saves_next_offset_atomically(tmp_path):
    path = tmp_path / "state.json"
    state = {}
    poller.process_update({"update_id": 22, "message": {"text": "unknown", "chat": {"id": 123}}}, state, sender=Mock(), state_path=path)
    restored = poller.load_state(path)
    assert restored["offset"] == 23
    assert 22 in restored["processed_update_ids"]
    assert not path.with_suffix(".json.tmp").exists()


def test_unknown_command_is_ignored(monkeypatch, tmp_path):
    monkeypatch.setattr(poller, "ALLOWED_CHAT_ID", "123")
    sender = Mock()
    assert poller.process_update(update(text="MAYBE"), {}, sender=sender, state_path=tmp_path / "state.json") == "ignored"
    sender.assert_not_called()


def test_send_telegram_checks_http_and_api_success(monkeypatch):
    monkeypatch.setattr(poller, "BOT_TOKEN", "test-token")
    session = FakeSession()
    poller.send_telegram(123, "ack", session=session)
    assert session.sent[0][1] == {"chat_id": "123", "text": "ack"}
    bad_http = FakeSession(post_response=FakeResponse(error=requests.HTTPError("403")))
    with pytest.raises(requests.HTTPError):
        poller.send_telegram(123, "ack", session=bad_http)
    bad_api = FakeSession(post_response=FakeResponse({"ok": False, "description": "chat not found"}))
    with pytest.raises(RuntimeError, match="chat not found"):
        poller.send_telegram(123, "ack", session=bad_api)


def test_get_updates_validates_api_and_offset(monkeypatch):
    monkeypatch.setattr(poller, "BOT_TOKEN", "test-token")
    session = FakeSession(get_response=FakeResponse({"ok": True, "result": [{"update_id": 30}]}))
    assert poller.get_telegram_updates(30, session=session) == [{"update_id": 30}]
    assert session.requested[0][1]["offset"] == 30
    bad = FakeSession(get_response=FakeResponse({"ok": False, "description": "Unauthorized"}))
    with pytest.raises(RuntimeError, match="Unauthorized"):
        poller.get_telegram_updates(session=bad)


def test_poller_has_no_live_order_execution_code():
    source = Path(poller.__file__).read_text(encoding="utf-8").lower()
    assert "place_order" not in source
    assert "/order/place" not in source
    assert "upstox" not in source
