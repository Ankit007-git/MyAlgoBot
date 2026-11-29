"""Fail-closed freshness and expiry checks."""
from datetime import datetime, timezone

def validate_temporal(signal, now=None, max_age_seconds=300):
    now=now or datetime.now(timezone.utc)
    try:
        created=datetime.fromisoformat(signal.created_at.replace("Z","+00:00"))
        expires=datetime.fromisoformat(signal.expires_at.replace("Z","+00:00"))
    except Exception: return ["invalid timestamps"]
    if created.tzinfo is None or expires.tzinfo is None or now.tzinfo is None: return ["timezone-aware timestamps required"]
    problems=[]
    if created>now: problems.append("signal creation is in the future")
    if (now-created).total_seconds()>max_age_seconds: problems.append("signal is stale")
    if now>=expires: problems.append("signal expired")
    return problems
