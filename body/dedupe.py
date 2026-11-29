"""Simple injectable dedupe store; persistent implementation is a later phase."""
class DedupeStore:
    def __init__(self): self._ids=set()
    def seen(self, signal_id): return signal_id in self._ids
    def mark(self, signal_id): self._ids.add(signal_id)
    def accept_once(self, signal_id):
        if self.seen(signal_id): return False
        self.mark(signal_id); return True
