"""Yu-Gi-Oh!: solo carte retro della lista di ping-carte (le più giocate in Edison e HAT).

Da ping-carte (repository pubblico) arrivano: la lista delle carte, le stampe con data di uscita del set
e lo storico dei prezzi Cardtrader di ogni stampa. Si tiene una copia compatta in cache.

- Singola: deve essere una stampa retro di una carta della lista, riconosciuta dal codice ("TAEV-EN012").
- Lotto: deve nominare una carta della lista, un set retro (nome o sigla) o un formato retro.
"""
import re
import statistics
from datetime import date, timedelta

from .parser import normalize, without_negations
from .rules import YEAR

# sigle di set che nei titoli sono quasi sempre parole normali
AMBIGUOUS_CODES = {"jump", "rod", "sod", "mov", "prom"}
AMBIGUOUS_NAMES = {"honest", "salvage", "supervise"}
RETRO_WORDS = re.compile("|".join([r"\bgoat\b", r"\bedison\b", r"\bhat format\b", r"\bretro\b", r"\bvintage\b",
                                   r"\bold ?school\b", YEAR(r"20(?:0[2-9]|1[0-4])")]))


def build(config, index, history, retro_until, today=None):
    """{"names": [...], "codes": [...], "sets": [...], "prints": {"TAEV-012": [[nome, rarità, {edizione: euro}]]}}"""
    since = ((today or date.today()) - timedelta(days=30)).isoformat()
    names = {normalize(n) for n in config.get("cards", [])}
    old = {c.lower() for c in config.get("old_expansion_codes", [])}
    codes, sets, prints = set(old), set(), {}
    for exp in index.get("expansions", {}).values():
        code, release = (exp.get("code") or "").lower(), (exp.get("release") or "")[:10]
        if not (code in old or (release and release <= retro_until)):
            continue
        codes.add(code)
        title = normalize(exp.get("name"))
        if release and len(title) >= 10 and " " in title:
            sets.add(title)
        for bp_id, bp in exp.get("blueprints", {}).items():
            num = re.match(r"\d{3}", str(bp.get("number") or ""))
            if not num or normalize(bp.get("name")) not in names:
                continue
            by_edition = {}
            for ed, key in (("1st", f"{bp_id}:1st"), ("unl", f"{bp_id}:unl"), ("", str(bp_id))):
                vals = [c for day, c in (history.get(key) or {}).items() if day >= since]
                if vals:
                    by_edition[ed] = round(statistics.median(vals) / 100, 2)
            if by_edition:
                prints.setdefault(f"{code.upper()}-{num.group()}", []).append(
                    [bp["name"], bp.get("rarity") or "", by_edition])
    return {"names": sorted(names), "codes": sorted(codes), "sets": sorted(sets), "prints": prints}


# condizione dichiarata nel titolo -> quota del prezzo (gli stessi fattori di ping-carte), dalla peggiore
CONDITIONS = [("PO", 0.4, r"\b(?:poor|damaged|dmg)\b"), ("PL", 0.55, r"\bhp\b|heav(?:y|ily) played"),
              ("MP", 0.7, r"\bmp\b|moderate(?:ly)? played|\bplayed\b"),
              ("SP", 0.85, r"\b(?:lp|sp|vlp)\b|(?:light|slight)(?:ly)? played")]


def condition(p):
    """(sigla, fattore) della condizione scritta nel titolo; (None, 1) se non c'è."""
    text = re.sub(r"(?:light|slight)(?:ly)? played", "lp", without_negations(p.norm))
    return next(((name, factor) for name, factor, pat in CONDITIONS if re.search(pat, text)), (None, 1))


def _plain(text):
    """Senza punteggiatura: "Starter Deck: Yugi" = "Starter Deck Yugi"."""
    return " ".join(re.findall(r"[a-z0-9]+", text))


class Retro:
    def __init__(self, data):
        self.prints = data.get("prints", {})
        names = sorted(set(data.get("names", [])) - AMBIGUOUS_NAMES, key=len, reverse=True)
        self.names = re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, names)) + r")(?![\w-])") if names else None
        self.codes = {c for c in data.get("codes", []) if len(c) >= 3} - AMBIGUOUS_CODES
        self.sets = [_plain(s) for s in data.get("sets", [])]

    def cards_in(self, p):
        """Carte della lista nominate nel titolo."""
        return list(dict.fromkeys(self.names.findall(p.norm))) if self.names else []

    def is_retro(self, p):
        """Il titolo parla di un formato, un set o un anno retro."""
        if RETRO_WORDS.search(p.norm) or p.vintage:
            return True
        plain = _plain(p.norm)
        if any(s in plain for s in self.sets):
            return True
        return any(t.split("-")[0] in self.codes for t in re.findall(r"[a-z0-9-]+", p.norm))

    def price(self, p):
        """(nome, rarità, euro) della stampa indicata dal codice, o None. Senza rarità o edizione nel
        titolo vale la versione più economica."""
        versions = self.prints.get(p.set_code or "")
        if not versions:
            return None
        named = [v for v in versions if v[1] and v[1].lower() in p.norm]
        if named:                                  # "ultra rare" contiene anche "rare": vince la più lunga
            longest = max(len(v[1]) for v in named)
            versions = [v for v in named if len(v[1]) == longest]
        edition = "1st" if re.search(r"\b(?:1st|first ed|1\.? ?ed)", p.norm) else \
            "unl" if re.search(r"\bunl(?:imited)?\b", p.norm) else None
        best = None
        for name, rarity, prices in versions:
            euro = prices.get(edition) or min(prices.values())
            if best is None or euro < best[2]:
                best = (name, rarity, euro)
        return best
