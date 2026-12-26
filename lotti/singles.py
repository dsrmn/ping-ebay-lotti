"""Valutazione delle carte singole.

- Pokémon: nome + numero di collezione ("Charizard ex 199/165") cercati nell'elenco carte di
  ping-pokemon, con il prezzo minimo Cardmarket di quella stampa (anche set giapponesi).
- Yu-Gi-Oh!: codice di stampa ("MACR-EN036"), con il prezzo YGOPRODeck di quella stampa
  (TCGplayer, in dollari) convertito in euro e ridotto per prudenza.
Se la carta non si riconosce con certezza non viene valutata: meglio perdere un'occasione
che segnalarne una falsa.
"""
import re

from .matcher import Matcher
from .parser import Parsed
from .retro import condition
from .valuation import Listing, Valuation, language_check, total_cost

GRADED = re.compile(r"\b(psa|bgs|cgc|beckett|graded|gradat\w*|gegradet|slab)\b")
LANG_TO_TCGDEX = {"japanese": "ja"}


class SinglesIndex:
    def __init__(self, game: str, refs: dict, retro=None):
        self.retro = retro        # Yu-Gi-Oh!: solo stampe retro della lista di ping-carte
        self.game = game
        self.refs = refs or {}
        names = {}
        if game == "pokemon":
            for key in self.refs:
                names[key.split("|")[0]] = 1.0
        self.names = Matcher(names, min_price=0) if names else None

    def __len__(self):
        return len(self.retro.prints) if self.retro else len(self.refs)


def evaluate_single(p: Parsed, lst: Listing, cfg: dict, index: SinglesIndex) -> Valuation:
    v = Valuation()
    sc = cfg["singles"]
    v.cost = total_cost(lst, cfg, 1)
    for reason, hit in (("falsi o proxy", p.fake), ("codici digitali", p.digital),
                        ("accessori o contenitori", p.empty), ("mystery box / 'fino a'", p.mystery),
                        ("prodotto sigillato", p.sealed)):
        if hit:
            v.excluded = reason
            return v
    if GRADED.search(p.norm):
        v.excluded = "carta gradata (valore non stimabile dal titolo)"
        return v
    lang, why = language_check(p, lst, cfg)
    if why:
        v.excluded = why
        return v
    if not index or not len(index):
        v.excluded = "prezzi delle carte singole non disponibili"
        return v

    ref, label = None, None
    mult = cfg.get("multipliers", {})
    if index.game == "pokemon":
        if not p.number or not index.names:
            v.excluded = "carta non riconosciuta (manca nome o numero)"
            return v
        want = LANG_TO_TCGDEX.get(lang, "en")
        for name, _, _ in index.names.find(p.norm, 3):
            versions = index.refs.get(f"{name}|{p.number}")
            if not versions:
                continue
            same = [x for x in versions if x[1] == want]
            if not same and lang not in ("korean", "chinese"):
                # i set giapponesi hanno numerazione propria: stesso nome e numero in un set
                # dell'altra lingua è un'altra carta, quindi quel prezzo non vale (in tutte e due
                # le direzioni). Coreane e cinesi seguono i set giapponesi o inglesi: per loro
                # va bene qualsiasi stampa, con il loro moltiplicatore
                continue
            same = same or versions
            low, ref_lang, exp = min(same, key=lambda x: x[0])
            ref = low
            if lang in ("korean", "chinese"):
                ref *= mult.get(lang, 1)
            label = f"{name.title()} {p.number} · {exp}"
            break
    else:
        if not p.set_code:
            v.excluded = "carta non riconosciuta (manca il codice di stampa)"
            return v
        region = p.set_region or ""
        if (region and region not in ("EN", "E")) or (not region and lang not in (None, "english")):
            # il prezzo per stampa viene da TCGplayer (USA): per le edizioni europee e asiatiche
            # dei vecchi set è completamente diverso, quindi meglio non valutarle
            v.excluded = "Yu-Gi-Oh!: prezzo per stampa affidabile solo per le carte inglesi"
            return v
        hit = index.retro.price(p) if index.retro else index.refs.get(p.set_code)
        if index.retro and not hit:
            v.excluded = "Yu-Gi-Oh!: non è una stampa retro della lista"
            return v
        if index.retro:
            name, rarity, euro = hit
            ref = euro * sc.get("ygo_cardtrader_factor", 0.85)
            label = f"{name} {p.set_code} ({rarity})"
            lst.listed = [name]
        elif hit:
            name, usd, rarity = hit
            ref = usd * sc.get("usd_to_eur", 0.92) * sc.get("ygo_tcgplayer_factor", 0.75)
            if lang in ("japanese", "korean", "chinese"):
                ref *= mult.get(lang, 1)
            label = f"{name} {p.set_code} ({rarity})"
    if not ref:
        v.excluded = "carta non riconosciuta nei prezzi di riferimento"
        return v

    value = ref * sc.get("condition_factor", 0.9)
    if index.retro:
        state, factor = condition(p)
        value *= factor
        if state:
            v.notes.append(f"condizione {state}")
        elif not re.search(r"\bnm\b|mint", p.norm):
            v.notes.append("condizione non indicata")
    elif p.damaged:
        value *= mult.get("damaged", 0.6)
        v.notes.append("carta rovinata")
    v.value = round(value, 2)
    v.lines.append((f"{label} · riferimento {ref:.2f} €".replace(".", ","), v.value))
    v.count = 1

    c = 1.0
    if index.retro:
        c -= 0.1 + (0.05 if "condizione non indicata" in v.notes else 0)
        v.notes.append("prezzo di quella stampa da ping-carte (Cardtrader)")
    elif index.game == "yugioh":
        c -= 0.35
        v.notes.append("prezzo da TCGplayer (USA) convertito")
    if lst.auction:
        c -= 0.1
        v.notes.append("asta: il prezzo salirà")
    if lst.shipping is None:
        c -= 0.1
        v.notes.append("spedizione non indicata")
    if lst.seller_feedback is not None and lst.seller_feedback < 10:
        c -= 0.15
        v.notes.append("venditore con pochi feedback")
    if not p.language:
        c -= 0.05
        v.notes.append("lingua dedotta dal Paese del venditore")
    v.confidence = round(max(c, 0), 2)
    fee = cfg["fees"]["cardmarket_pct"] / 100
    v.profit = round(v.value * (1 - fee) - v.cost, 2)
    v.ratio = round(v.value / v.cost, 2) if v.cost else 0
    return v


def is_single_deal(v: Valuation, cfg: dict) -> bool:
    sc = cfg["singles"]
    return (not v.excluded and v.profit >= sc["min_profit_eur"] and v.ratio >= sc["min_ratio"]
            and v.confidence >= cfg["notify"]["min_confidence"])
