"""Validated signal contract for Brain -> Body; deliberately order-free."""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Literal

Side = Literal["BUY", "SELL"]

@dataclass(frozen=True)
class Signal:
    signal_id: str
    strategy: str
    symbol: str
    exchange: str
    timeframe: str
    side: Side
    entry: float
    stop_loss: float
    target: float
    created_at: str
    expires_at: str
    status: str = "SIGNAL_ONLY"

    def validate(self) -> list[str]:
        errors=[]
        for name in ("signal_id","strategy","symbol","exchange","timeframe"):
            if not getattr(self,name).strip(): errors.append(f"{name} required")
        if self.side not in ("BUY","SELL"): errors.append("side must be BUY or SELL")
        if not all(isinstance(x,(int,float)) and x>0 for x in (self.entry,self.stop_loss,self.target)): errors.append("prices must be positive numbers")
        if self.side=="BUY" and not (self.stop_loss < self.entry < self.target): errors.append("BUY levels must satisfy stop < entry < target")
        if self.side=="SELL" and not (self.target < self.entry < self.stop_loss): errors.append("SELL levels must satisfy target < entry < stop")
        try:
            created=datetime.fromisoformat(self.created_at.replace("Z","+00:00"))
            expires=datetime.fromisoformat(self.expires_at.replace("Z","+00:00"))
            if expires<=created: errors.append("expiry must follow creation")
        except Exception: errors.append("timestamps must be ISO-8601")
        if self.status!="SIGNAL_ONLY": errors.append("Body accepts only SIGNAL_ONLY status")
        return errors

    def to_dict(self): return asdict(self)
