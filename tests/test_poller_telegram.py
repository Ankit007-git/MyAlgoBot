import poller

class FakeResponse:
    def __init__(self, payload=None): self._payload=payload or {"ok":True}
    def raise_for_status(self): pass
    def json(self): return self._payload

class FakeSession:
    def __init__(self): self.sent=[]
    def post(self,url,json,timeout): self.sent.append((url,json)); return FakeResponse({"ok":True,"result":{"message_id":1}})

def test_process_yes_sends_ack_and_never_calls_broker(monkeypatch):
    monkeypatch.setattr(poller,"ALLOWED_CHAT_ID","123")
    sent=[]
    monkeypatch.setattr(poller,"send_telegram",lambda chat_id,msg: sent.append((chat_id,msg)))
    result=poller.process_update({"update_id":7,"message":{"text":"YES","chat":{"id":123}}})
    assert result is True
    assert sent[0][0]==123
    assert "YES received" in sent[0][1]
    assert "no broker order" in sent[0][1]

def test_process_wrong_chat_does_not_reply(monkeypatch):
    monkeypatch.setattr(poller,"ALLOWED_CHAT_ID","123")
    monkeypatch.setattr(poller,"send_telegram",lambda *args: (_ for _ in ()).throw(AssertionError("must not send")))
    assert poller.process_update({"message":{"text":"YES","chat":{"id":999}}}) is False

def test_send_telegram_uses_chat_and_checks_success(monkeypatch):
    monkeypatch.setattr(poller,"BOT_TOKEN","test-token")
    session=FakeSession()
    poller.send_telegram(123,"ack",session=session)
    assert session.sent[0][1]=={"chat_id":"123","text":"ack"}
