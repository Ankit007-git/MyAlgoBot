from body.telegram_commands import handle_update

def upd(text, chat_id=123):
    return {"message":{"text":text,"chat":{"id":chat_id}}}

def test_yes_acknowledged_without_execution():
    reply=handle_update(upd("YES"),"123")
    assert "YES received" in reply and "no broker order" in reply

def test_yes_case_and_whitespace():
    assert "YES received" in handle_update(upd(" yes "),"123")

def test_no_acknowledged():
    assert "NO received" in handle_update(upd("NO"),"123")

def test_start_help():
    assert "connected" in handle_update(upd("/start"),"123")

def test_reject_unapproved_chat():
    assert handle_update(upd("YES",999),"123") is None

def test_ignore_unknown_command():
    assert handle_update(upd("MAYBE"),"123") is None

def test_missing_allowed_chat_fails_closed():
    assert handle_update(upd("YES"),"") is None
