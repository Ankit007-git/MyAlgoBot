import pytest
import requests
import poller


class FakeResponse:
    def __init__(self, payload=None, error=None):
        self._payload = payload or {"ok": True}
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


def test_process_yes_sends_ack_and_never_calls_broker(monkeypatch):
    monkeypatch.setattr(poller, "ALLOWED_CHAT_ID", "123")
    sent = []
    monkeypatch.setattr(poller, "send_telegram", lambda chat_id, msg: sent.append((chat_id, msg)))
    result = poller.process_update({"update_id": 7, "message": {"text": "YES", "chat": {"id": 123}}})
    assert result is True
    assert sent[0][0] == 123
    assert "YES received" in sent[0][1]
    assert "no broker order" in sent[0][1]


def test_process_wrong_chat_does_not_reply(monkeypatch):
    monkeypatch.setattr(poller, "ALLOWED_CHAT_ID", "123")
    monkeypatch.setattr(poller, "send_telegram", lambda *args: (_ for _ in ()).throw(AssertionError("must not send")))
    assert poller.process_update({"message": {"text": "YES", "chat": {"id": 999}}}) is False


def test_send_telegram_uses_chat_and_checks_success(monkeypatch):
    monkeypatch.setattr(poller, "BOT_TOKEN", "test-token")
    session = FakeSession()
    poller.send_telegram(123, "ack", session=session)
    assert session.sent[0][1] == {"chat_id": "123", "text": "ack"}


def test_send_telegram_raises_on_http_error(monkeypatch):
    monkeypatch.setattr(poller, "BOT_TOKEN", "test-token")
    session = FakeSession(post_response=FakeResponse(error=requests.HTTPError("bad status")))
    with pytest.raises(requests.HTTPError):
        poller.send_telegram(123, "ack", session=session)


def test_send_telegram_raises_when_telegram_api_returns_not_ok(monkeypatch):
    monkeypatch.setattr(poller, "BOT_TOKEN", "test-token")
    session = FakeSession(post_response=FakeResponse({"ok": False, "description": "chat not found"}))
    with pytest.raises(RuntimeError, match="chat not found"):
        poller.send_telegram(123, "ack", session=session)


def test_get_updates_passes_offset_and_returns_updates(monkeypatch):
    monkeypatch.setattr(poller, "BOT_TOKEN", "test-token")
    updates = [{"update_id": 20}]
    session = FakeSession(get_response=FakeResponse({"ok": True, "result": updates}))
    assert poller.get_telegram_updates(20, session=session) == updates
    assert session.requested[0][1]["offset"] == 20


def test_get_updates_detects_webhook_conflict(monkeypatch):
    monkeypatch.setattr(poller, "BOT_TOKEN", "test-token")
    session = FakeSession(get_response=FakeResponse({
        "ok": False, "description": "Conflict: can't use getUpdates method while webhook is active"
    }))
    with pytest.raises(RuntimeError, match="webhook is configured"):
        poller.get_telegram_updates(session=session)


def test_get_updates_raises_on_other_api_error(monkeypatch):
    monkeypatch.setattr(poller, "BOT_TOKEN", "test-token")
    session = FakeSession(get_response=FakeResponse({"ok": False, "description": "Unauthorized"}))
    with pytest.raises(RuntimeError, match="Unauthorized"):
        poller.get_telegram_updates(session=session)


def test_process_updates_advances_offset_for_all_successful_updates(monkeypatch):
    processed = []
    monkeypatch.setattr(poller, "process_update", lambda update: processed.append(update["update_id"]))
    batch = [{"update_id": 10}, {"update_id": 12}]
    assert poller.process_updates(batch, offset=9) == 13
    assert processed == [10, 12]


def test_process_updates_does_not_move_offset_backwards(monkeypatch):
    monkeypatch.setattr(poller, "process_update", lambda update: None)
    batch = [{"update_id": 8}, {"update_id": 11}]
    assert poller.process_updates(batch, offset=10) == 12


def test_process_updates_does_not_acknowledge_failed_update(monkeypatch):
    processed = []

    def fail_on_second(update):
        processed.append(update["update_id"])
        if update["update_id"] == 12:
            raise RuntimeError("Telegram sendMessage failed")

    monkeypatch.setattr(poller, "process_update", fail_on_second)
    batch = [{"update_id": 10}, {"update_id": 12}, {"update_id": 13}]
    with pytest.raises(RuntimeError, match="sendMessage failed"):
        poller.process_updates(batch, offset=9)

    # main() assigns the returned offset only if the whole batch succeeds.
    # Therefore an exception leaves its prior offset (9) unchanged for retry.
    assert processed == [10, 12]
