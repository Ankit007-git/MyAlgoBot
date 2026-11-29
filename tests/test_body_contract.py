from datetime import datetime, timezone, timedelta
from body.signal_contract import Signal
from body.signal_guard import validate_temporal
from body.dedupe import DedupeStore

def sample(side="BUY"):
    now=datetime.now(timezone.utc)
    return Signal("id-1","test","ABC","NSE","1d",side,100,95,110,now.isoformat(),(now+timedelta(minutes=5)).isoformat())

def test_valid_buy_contract(): assert sample().validate()==[]
def test_buy_levels_rejected(): assert sample().__class__(**{**sample().to_dict(),"stop_loss":101}).validate()
def test_signal_only_status_required(): assert sample().__class__(**{**sample().to_dict(),"status":"EXECUTE"}).validate()
def test_temporal_fresh(): assert validate_temporal(sample())==[]
def test_dedupe_accepts_only_once():
    d=DedupeStore(); assert d.accept_once("x"); assert not d.accept_once("x")
