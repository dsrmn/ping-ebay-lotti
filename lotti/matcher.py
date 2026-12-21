"""Riconosce i nomi di carte specifiche nel titolo (es. "Charizard ex", "Blue-Eyes White Dragon")."""
import re

# parole che da sole non bastano a identificare una carta
STOP = {"lotto", "lot", "carte", "cards", "pokemon", "yugioh", "holo", "rare", "ex", "gx", "v", "promo",
        "collezione", "collection", "karten", "konvolut", "deck", "mazzo", "set", "base", "dragon", "dark",
        "magician", "rocket", "team", "energy", "energia"}


def _tokens(text):
    return re.findall(r"[a-z0-9'\-\.]+", text)


class Matcher:
    def __init__(self, prices: dict, min_price: float = 2.0):
        self.by_first = {}
        for name, price in prices.items():
            if price < min_price:
                continue
            toks = _tokens(name)
            if not toks:
                continue
            if len(toks) == 1 and (len(name) < 7 or name in STOP):
                continue
            if all(t in STOP for t in toks):
                continue
            self.by_first.setdefault(toks[0], []).append((toks, name, price))
        for lst in self.by_first.values():
            lst.sort(key=lambda x: -len(x[0]))   # prima i nomi più lunghi

    def find(self, norm_title: str, max_names: int = 6):
        """[(nome, prezzo, quantità)] trovati nel titolo normalizzato."""
        toks = _tokens(norm_title)
        found, i, used = [], 0, set()
        while i < len(toks):
            match = None
            for name_toks, name, price in self.by_first.get(toks[i], []):
                n = len(name_toks)
                if toks[i:i + n] == name_toks:
                    match = (n, name, price)
                    break
            if match and match[1] not in used:
                n, name, price = match
                qty = 1
                after_lot = i >= 2 and toks[i - 2] in {"lot", "lotto", "lote", "konvolut", "of", "di", "de", "von"}
                if i > 0 and not after_lot and re.fullmatch(r"(\d+)x?", toks[i - 1]):
                    q = int(re.match(r"\d+", toks[i - 1]).group())
                    if 1 <= q <= 20:
                        qty = q
                found.append((name, price, qty))
                used.add(name)
                i += n
                if len(found) >= max_names:
                    break
            else:
                i += 1
        return found
