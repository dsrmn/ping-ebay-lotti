"""Lettura del titolo di un lotto: numero di carte, carte di valore, segnali di rischio."""
import re
import unicodedata
from dataclasses import dataclass, field

from . import rules


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    t = t.replace("’", "'").replace("|", " ").replace("/", " / ")
    return re.sub(r"\s+", " ", t).strip()


def _any(patterns, text):
    return next((p for p in patterns if re.search(p, text)), None)


def _number(s: str):
    """'1.500' / '1 500' / '1500' / '1,5k' -> 1500."""
    s = s.strip().lower().replace(" ", "")
    k = s.endswith("k")
    s = s.rstrip("k")
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):
        n = int(re.sub(r"[.,]", "", s))
    else:
        try:
            n = float(s.replace(",", "."))
        except ValueError:
            return None
    n = n * 1000 if k else n
    return int(n) if n >= 1 else None


@dataclass
class Parsed:
    title: str
    game: str
    norm: str = ""
    count: int | None = None
    count_approx: bool = False          # "500+" o "circa 500"
    hits: dict = field(default_factory=dict)         # rarità -> quantità
    generic_hits: list = field(default_factory=list)  # rarità nominate senza quantità
    only: str | None = None              # "solo EX" -> "ex"
    fake: str | None = None
    digital: str | None = None
    empty: str | None = None
    mystery: str | None = None
    sealed: str | None = None
    damaged: bool = False
    language: str | None = None          # japanese / korean / chinese
    other_game: str | None = None
    vintage: bool = False
    keyword_count: int = 0               # quante parole-rarità diverse (titoli "pieni di chiavi")


COUNT_PATTERNS = [
    # 500 carte / 200x karten / 1.500 cards / 300+ cartes
    rf"(?<![\w.,])(\d[\d.,]*k?)\s*(\+)?\s*x?\s*{rules.CARD_WORDS}\b",
    # 2000 pokemon cards / 300 yugioh karten
    rf"(?<![\w.,])(\d[\d.,]*k?)\s*(\+)?\s*x?\s*(?:pokemon|yu-?gi-?oh|ygo)\s+{rules.CARD_WORDS}\b",
    # lotto 500 / konvolut 200 / lot of 50
    rf"{rules.LOT_WORDS}\s+(?:di|da|of|von|de|mit|con|avec)?\s*(?:circa|ca\.?|ueber|uber|over|oltre|plus de|mas de)?\s*(\d[\d.,]*k?)\s*(\+)?",
    # 200+ card lot
    r"(?<![\w.,])(\d[\d.,]*k?)\s*(\+)\s*(?:" + rules.CARD_WORDS[3:-1] + r"|lot|lotto)",
]


def parse_count(text: str):
    for pat in COUNT_PATTERNS:
        for m in re.finditer(pat, text):
            n = _number(m.group(1))
            if n is None or n > 100000:
                continue
            # "lotto 2023" o "set 151": anni e numeri di set non sono quantità
            if 1990 <= n <= 2030 and not re.search(rules.CARD_WORDS, text[m.end(1):m.end(1) + 22]):
                continue
            approx = bool(m.group(2)) or bool(re.search(r"(circa|ca\.?|uber|ueber|over|oltre|plus de|mas de)\s*$",
                                                        text[max(0, m.start(1) - 12):m.start(1)]))
            return n, approx
    return None, False


def parse_hits(text: str, game: str):
    """Ritorna ({rarità: quantità}, [rarità senza quantità], solo, n_parole)."""
    hits, generic = {}, []
    consumed = [False] * len(text)
    only = None
    keywords = 0
    for key, patterns in rules.HITS[game]:
        found_any = False
        for pat in patterns:
            for m in re.finditer(pat, text):
                s, e = m.start(), m.end()
                if any(consumed[s:e]):
                    continue
                found_any = True
                for i in range(s, e):
                    consumed[i] = True
                before = text[max(0, s - 14):s]
                after = text[e:e + 10]
                q = re.search(r"(\d[\d.,]*)\s*(?:\+)?\s*x?\s*(?:carte |cards? |karten )?$", before)
                q2 = re.match(r"^\s*x\s*(\d+)\b", after)   # "ex x5"
                qty = _number(q.group(1)) if q else (_number(q2.group(1)) if q2 else None)
                # "lotto 500 ... holo": il numero davanti è il totale, non le holo
                if qty and re.search(rules.CARD_WORDS + r"\s*$", before):
                    qty = None
                if qty and qty <= 5000:
                    hits[key] = hits.get(key, 0) + qty
                else:
                    if re.search(rules.ONLY_WORDS + r"\s*$", before):
                        only = key
                    elif key not in generic and key not in hits:
                        generic.append(key)
        if found_any:
            keywords += 1
    generic = [g for g in generic if g not in hits]
    return hits, generic, only, keywords


def detect_game(text: str, default: str) -> str:
    if default in rules.GAME_WORDS and _any(rules.GAME_WORDS[default], text):
        return default
    for g, pats in rules.GAME_WORDS.items():
        if _any(pats, text):
            return g
    return default


def parse(title: str, game: str) -> Parsed:
    t = normalize(title)
    p = Parsed(title=title, game=game, norm=t)
    p.count, p.count_approx = parse_count(t)
    p.hits, p.generic_hits, p.only, p.keyword_count = parse_hits(t, game)
    p.fake = _any(rules.FAKE, t)
    p.digital = _any(rules.DIGITAL, t)
    p.empty = _any(rules.EMPTY, t)
    p.mystery = _any(rules.MYSTERY, t)
    p.sealed = _any(rules.SEALED, t)
    p.damaged = bool(_any(rules.DAMAGED, t))
    p.language = next((lang for lang, pats in rules.LANGUAGE.items() if _any(pats, t)), None)
    p.other_game = _any(rules.OTHER_GAMES[game], t)
    p.vintage = bool(_any(rules.VINTAGE[game], t))
    return p
