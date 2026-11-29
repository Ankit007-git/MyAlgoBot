"""Telegram command handling for MyAlgoBot. No broker execution is permitted."""

def handle_update(update, allowed_chat_id):
    message = update.get("message") or update.get("edited_message") or {}
    chat = message.get("chat") or {}
    chat_id = str(chat.get("id", ""))
    if not allowed_chat_id or chat_id != str(allowed_chat_id):
        return None
    text = (message.get("text") or "").strip().upper()
    if text in ("/START", "/HELP"):
        return "MyAlgoBot connected. Reply YES to acknowledge a signal or NO to dismiss it. Signal-only mode: no orders are placed."
    if text == "YES":
        return "✅ YES received. Acknowledgement recorded. Signal-only mode is active; no broker order was placed."
    if text == "NO":
        return "❎ NO received. Signal dismissed. No broker order was placed."
    return None
