"""Lettura del titolo di un lotto: numero di carte, carte di valore, segnali di rischio."""
import re
import unicodedata
from dataclasses import dataclass, field

from . import rules


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    t = t.replace("’", "'").replace("|", " ").replace("/", " / ")
    return re.sub(r"\s+", " ", t).strip()


def without_negations(t: str) -> str:
    """Il titolo normalizzato senza le frasi che negano un danno ("never played", "non rovinate")."""
    for pat in rules.NOT_DAMAGED:
        t = re.sub(pat, " ", t)
    return t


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
    language: str | None = None          # prima lingua dichiarata nel titolo
    languages: list = field(default_factory=list)   # tutte le lingue dichiarate
    number: str | None = None            # numero di collezione Pokémon ("126" da "126/100")
    set_code: str | None = None          # codice Yu-Gi-Oh! senza regione ("BOSH-047")
    set_region: str | None = None        # regione del codice ("EN", "JP"…)
    other_game: str | None = None
    vintage: bool = False
    single: str | None = None            # sembra una carta singola, non un lotto
    keyword_count: int = 0               # quante parole-rarità diverse (titoli "pieni di chiavi")


COUNT_PATTERNS = [
    # 500 carte / 200x karten / 1.500 cards / 300+ cartes
    rf"(?<![\w.,/])(\d[\d.,]*k?)\s*(\+)?\s*(?:x|-)?\s*{rules.CARD_WORDS}\b",
    # 2000 pokemon cards / 300 yugioh karten
    rf"(?<![\w.,])(\d[\d.,]*k?)\s*(\+)?\s*x?\s*(?:pokemon|yu-?gi-?oh|ygo)\s+{rules.CARD_WORDS}\b",
    # lotto 500 / konvolut 200 / lot of 50
    rf"{rules.LOT_WORDS}\s+(?:di|da|of|von|de|mit|con|avec)?\s*(?:circa|ca\.?|ueber|uber|over|oltre|plus de|mas de)?\s*(\d[\d.,]*k?)\s*(\+)?",
    # 200+ card lot
    r"(?<![\w.,])(\d[\d.,]*k?)\s*(\+)\s*(?:" + rules.CARD_WORDS[3:-1] + r"|lot|lotto)",
]


def parse_count(text: str):
    for idx, pat in enumerate(COUNT_PATTERNS):
        for m in re.finditer(pat, text):
            n = _number(m.group(1))
            if n is None or n > 100000:
                continue
            # "Start Deck 100", "PSA 10", "126/100": non è il numero di carte
            if re.search(r"(?:/|\b(?:deck|set|psa|bgs|cgc|n\.|no\.|nr\.?|vol\.?|wave))\s*$", text[:m.start(1)]):
                continue
            # un anno ("1999 Pokemon Card", "lotto 2023") non è una quantità, a meno che sia
            # scritto proprio come "2000 carte" o "lotto 2000 carte"
            if 1990 <= n <= 2035 and re.fullmatch(r"\d{4}", m.group(1)):
                follows = re.match(r"\s*\+?\s*x?\s*" + rules.CARD_WORDS + r"\b", text[m.end(1):])
                plural = follows and not re.match(r"\s*(?:card|carta|karte)\b", text[m.end(1):])
                if not plural:
                    continue
            approx = bool(m.group(2)) or bool(re.search(r"(circa|ca\.?|uber|ueber|over|oltre|plus de|mas de)\s*$",
                                                        text[max(0, m.start(1) - 12):m.start(1)]))
            return n, approx, idx
    return None, False, None


QTY_BLOCKERS = re.compile(r"(?:#|/|\b(?:deck|set|n\.|no\.|nr\.?|psa|bgs|cgc|grade|gem mint|mint|m|sv|swsh|sm|s|ed|edition|serie|wave|vol\.?|pack|box|display|booster|tin))\s*$")


def _is_quantity(num: str, before: str, has_x: bool) -> bool:
    """Un numero davanti a una rarità è una quantità solo se non è un anno, un numero
    di collezione ("126/100", "076"), un voto ("PSA 10") o un numero di set ("Start Deck 100")."""
    n = int(num)
    if n == 0 or n > 2000:
        return False
    if 1990 <= n <= 2035:
        return False
    if num.startswith("0") and len(num) > 1:
        return False
    if has_x:
        return True
    return not QTY_BLOCKERS.search(before.rstrip())


def parse_hits(text: str, game: str, count=None):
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
                prefix = text[:s]
                q = re.search(r"(?<![\w/#.,-])(\d{1,4})\s*(\+)?\s*(x)?\s*(?:carte |cards? |karten )?$", prefix)
                q2 = re.match(r"^\s*x\s*(\d+)\b", after)   # "ex x5"
                qty = None
                if q and len(prefix) - q.start() <= 16 and _is_quantity(q.group(1), prefix[:q.start()], bool(q.group(3))):
                    qty = int(q.group(1))
                elif q2:
                    qty = int(q2.group(1))
                # "lotto 500 ... holo": il numero davanti è il totale, non le holo
                if qty and re.search(rules.CARD_WORDS + r"\s*$", before):
                    qty = None
                if qty and not count and qty > 60:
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
    p.count, p.count_approx, source = parse_count(t)
    p.hits, p.generic_hits, p.only, p.keyword_count = parse_hits(t, game, p.count)
    p.fake = _any(rules.FAKE, t)
    p.digital = _any(rules.DIGITAL, t)
    p.empty = _any(rules.EMPTY, t)
    p.mystery = _any(rules.MYSTERY, t)
    p.sealed = _any(rules.SEALED, t)
    p.damaged = bool(_any(rules.DAMAGED, without_negations(t)))
    p.languages = [lang for lang, pats in rules.LANGUAGE.items() if _any(pats, t)]
    p.language = p.languages[0] if p.languages else None
    m = re.search(r"(?<![\w/])([a-z]{0,3})0*(\d{1,3})\s*/\s*([a-z]{0,3})?\d{1,3}\b", t)
    if m:
        p.number = f"{m.group(1)}{int(m.group(2))}"
    else:
        m = re.search(r"\b(tg|gg|svp|swsh|sm|xy|bw)\s*0*(\d{1,3})\b", t)
        if m:
            p.number = f"{m.group(1)}{int(m.group(2))}"
    m = re.search(r"\b([a-z0-9]{2,5})-([a-z]{1,2})?(\d{3})\b", t)
    if m and game == "yugioh":
        p.set_code = f"{m.group(1)}-{m.group(3)}".upper()
        p.set_region = (m.group(2) or "").upper() or None
    p.other_game = _any(rules.OTHER_GAMES[game], t)
    p.vintage = bool(_any(rules.VINTAGE[game], t))
    # "Legendary Collection" è un set, non un lotto: qui contano solo le parole da lotto vere
    has_lot_word = bool(re.search(r"\b(?:lotto|lotti|lot|lots|lote|konvolut|bundle|bulk|paket|job ?lot)\b", t))
    if not p.count and not has_lot_word:
        if re.search(r"\b\d{1,3}\s*/\s*\d{2,3}\b", t) or re.search(r"\b[a-z]{2,5}\d?-(?:[a-z]{2})?\d{3}\b", t):
            p.single = "numero di collezione senza parole da lotto"
        elif re.search(r"\b(?:psa|bgs|cgc)\s*\d", t):
            p.single = "carta gradata singola"
    # "Classic Collection 24 CGC 10": numero preso da "collection", ma è una gradata singola
    if not p.single and re.search(r"\b(?:psa|bgs|cgc)\s*(?:\d|pristine|gem)", t) and source not in (0, 1) \
            and (p.count or 0) <= 30:
        p.single = "carta gradata singola"
        p.count = None
    return p
