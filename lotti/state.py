"""Lotti già notificati. Si salva solo un'impronta anonima dell'id inserzione (niente titoli,
venditori o link), il prezzo notificato e la data."""
import hashlib
import json
import os
import time

STATE_FILE = os.path.join("state", "seen.json")
KEEP_DAYS = 30


def fingerprint(item_id: str) -> str:
    return hashlib.sha256(("ping-ebay-lotti:" + item_id).encode()).hexdigest()[:16]


class State:
    def __init__(self, path=STATE_FILE):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            self.data = {}
        self.data.setdefault("seen", {})
        self.data.setdefault("last_api_alert", 0)

    def check(self, item_id, cost, drop_pct):
        """'new' se mai notificato, 'drop' se ora costa almeno drop_pct% meno, altrimenti None.
        Ritorna anche il costo precedente."""
        prev = self.data["seen"].get(fingerprint(item_id))
        if prev is None:
            return "new", None
        old = prev["c"] / 100
        if cost <= old * (1 - drop_pct / 100):
            return "drop", old
        return None, old

    def remember(self, item_id, cost):
        self.data["seen"][fingerprint(item_id)] = {"c": int(round(cost * 100)), "t": int(time.time())}

    def save(self):
        limit = time.time() - KEEP_DAYS * 86400
        self.data["seen"] = {k: v for k, v in self.data["seen"].items() if v.get("t", 0) >= limit}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        # file temporaneo e poi sostituzione in un colpo solo: un giro interrotto
        # a metà scrittura non lascia un seen.json troncato
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, separators=(",", ":"), sort_keys=True)
            f.write("\n")
        os.replace(tmp, self.path)
