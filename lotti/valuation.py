"""Valore stimato, utile netto e affidabilità di un lotto."""
import re
from dataclasses import dataclass, field

from . import rules
from .parser import Parsed

LABELS = {
    "pokemon": {"sir": "Special Illustration", "alt_art": "Alt Art", "ir": "Illustration Rare",
                "secret": "Secret/Gold", "full_art": "Full Art", "trainer_gallery": "Trainer Gallery",
                "vmax": "VMAX", "vstar": "VSTAR", "gx": "GX", "ex": "EX/ex", "v": "V", "radiant": "Radiosa",
                "shiny": "Shiny", "first_ed": "Prima edizione", "graded": "Gradata", "ultra_rare": "Ultra Rare",
                "reverse": "Reverse", "holo": "Holo", "promo": "Promo", "rare": "Rara"},
    "yugioh": {"starlight": "Starlight", "ghost": "Ghost", "collectors": "Collector's", "qcsr": "Quarter Century",
               "ultimate": "Ultimate", "prismatic": "Prismatic", "platinum": "Platinum", "gold": "Gold",
               "secret": "Secret", "ultra": "Ultra", "super": "Super", "first_ed": "1ª edizione",
               "graded": "Gradata", "holo": "Holo", "rare": "Rara"},
}
CONF_LABEL = [(0.7, "alta"), (0.5, "media"), (0.0, "bassa")]
NAME_SUFFIX = {"vmax": "vmax", "vstar": "vstar", "gx": "gx", "ex": "ex", "v": "v"}


@dataclass
class Listing:
    title: str
    price: float
    shipping: float | None = 0.0      # None = non indicata
    game: str = "pokemon"
    auction: bool = False
    bids: int = 0
    hours_left: float | None = None
    seller: str = ""
    seller_feedback: int | None = None
    seller_pct: float | None = None
    country: str = ""
    marketplace: str = "EBAY_IT"
    url: str = ""
    image: str = ""
    item_id: str = ""
    single: bool = False
    listed: list = field(default_factory=list)   # carte della lista di ping-carte (Yu-Gi-Oh!)
    import_costs: float = 0.0          # IVA, dazio e gestione doganale stimati (fuori UE)
    ship_to: str = "IT"                # Paese in cui arriva il pacco del venditore
    forwarding: float = 0.0            # inoltro stimato verso l'Italia, se ship_to non è l'Italia
    shipping_estimated: bool = False   # spedizione non indicata, usata quella di config.import


@dataclass
class Valuation:
    value: float = 0.0
    cost: float = 0.0
    profit: float = 0.0
    ratio: float = 0.0
    confidence: float = 1.0
    excluded: str | None = None        # motivo per cui il lotto non è valutabile
    lines: list = field(default_factory=list)   # (descrizione, euro)
    notes: list = field(default_factory=list)   # perché l'affidabilità scende
    count: int | None = None

    @property
    def confidence_label(self):
        return next(lbl for th, lbl in CONF_LABEL if self.confidence >= th)


def _e(x):
    return f"{x:.2f}".replace(".", ",")


def _fmt_n(n):
    return f"{n:,}".replace(",", ".")


def total_cost(lst: "Listing", cfg: dict, count: int | None = None) -> float:
    """Prezzo + spedizione + costi d'importazione stimati per i Paesi in config.import.countries.
    Se il pacco arriva a un indirizzo estero (ship_to) si aggiunge l'inoltro verso l'Italia,
    che cresce col numero di carte. L'IVA si calcola anche su spedizione, inoltro e diritti."""
    ic = cfg.get("import") or {}
    shipping = lst.shipping
    lst.import_costs, lst.forwarding, lst.shipping_estimated = 0.0, 0.0, False
    if (lst.country or "").upper() in ic.get("countries", []):
        if shipping is None:
            if lst.ship_to != "IT":
                shipping = round(ic.get("domestic_shipping_eur", 0)
                                 + (count or 1) / 100 * ic.get("domestic_shipping_per_100_cards_eur", 0), 2)
            else:
                shipping = ic.get("default_shipping_eur", 0)
            lst.shipping_estimated = True
        if lst.ship_to != "IT":
            fw = (ic.get("forwarding") or {}).get(lst.ship_to, {})
            lst.forwarding = round(fw.get("base_eur", 0) + (count or 1) / 100 * fw.get("per_100_cards_eur", 0), 2)
        transport = shipping + lst.forwarding
        duties = ic.get("handling_eur", 0)
        if lst.price <= ic.get("low_value_limit_eur", 150):
            duties += ic.get("low_value_duty_eur", 0) + ic.get("national_fee_eur", 0)
        else:
            duties += (lst.price + transport) * ic.get("duty_pct", 0) / 100 + ic.get("clearance_eur", 0)
        vat = (lst.price + transport + duties) * ic.get("vat_pct", 0) / 100
        lst.import_costs = round(duties + vat, 2)
    return round(lst.price + (shipping or 0) + lst.forwarding + lst.import_costs, 2)


def language_check(p: Parsed, lst: "Listing", cfg: dict):
    """(lingua, motivo di esclusione). Le lingue ammesse sono in config.languages.allowed.
    Se il titolo non dice la lingua, la si deduce dal Paese del venditore."""
    lc = cfg.get("languages", {})
    allowed = set(lc.get("allowed", []))
    if not allowed:
        return p.language, None
    label = rules.LANGUAGE_LABEL
    if p.languages:
        ok = [lang for lang in p.languages if lang in allowed]
        if ok:
            return ok[0], None
        return p.languages[0], f"lingua {label.get(p.languages[0], p.languages[0])}"
    if lc.get("assume_from_seller_country", True):
        guess = rules.COUNTRY_LANGUAGE.get((lst.country or "").upper())
        if guess and guess not in allowed:
            return guess, f"lingua non indicata, probabilmente {label.get(guess, guess)} (venditore in {lst.country})"
        return guess, None
    return None, None


def evaluate(p: Parsed, lst: Listing, cfg: dict, matcher=None) -> Valuation:
    v = Valuation()
    game = p.game
    vals = cfg["values"][game]
    hit_vals = vals["hits"]
    v.cost = total_cost(lst, cfg, p.count)

    # --- esclusioni ---------------------------------------------------------------
    for reason, hit in (("falsi o proxy", p.fake), ("codici digitali", p.digital),
                        ("accessori o contenitori", p.empty), ("mystery box / 'fino a'", p.mystery),
                        ("prodotto sigillato (non valutabile dal titolo)", p.sealed),
                        ("carta singola, non un lotto", p.single)):
        if hit:
            v.excluded = reason
            return v
    lang, why = language_check(p, lst, cfg)
    if why:
        v.excluded = why
        return v
    words = [w.lower() for w in cfg.get("exclude_words", [])]
    if any(w and w in p.norm for w in words):
        v.excluded = "parola esclusa"
        return v
    if lst.seller and lst.seller.lower() in [s.lower() for s in cfg.get("exclude_sellers", [])]:
        v.excluded = "venditore escluso"
        return v

    # --- carte nominate -----------------------------------------------------------
    hits = dict(p.hits)
    generic = list(p.generic_hits)
    named_value, named_qty = 0.0, 0
    nc = cfg.get("named_cards", {})
    if matcher:
        for name, price, qty in matcher.find(p.norm, nc.get("max_per_title", 6)):
            unit = round(price * nc.get("condition_factor", 0.8), 2)
            suffix_key = NAME_SUFFIX.get(name.split()[-1])
            # "Umbreon VMAX alt art": la rarità senza quantità descrive la carta nominata,
            # quindi vale almeno quanto quella rarità e non si conta una seconda volta
            best = max((k for k in generic if hit_vals.get(k, 0) >= 1), key=lambda k: hit_vals[k], default=None)
            if best:
                generic.remove(best)
                if hit_vals[best] > unit:
                    unit = float(hit_vals[best])
                    name = f"{name} {LABELS[game].get(best, best).lower()}"
            named_value += unit * qty
            named_qty += qty
            v.lines.append((f"{qty}× {name.title()} ({_e(unit)} €)" if qty > 1 else f"{name.title()} ({_e(unit)} €)",
                            unit * qty))
            key = suffix_key
            if key in generic:
                generic.remove(key)
            elif key in hits:
                hits[key] = max(0, hits[key] - qty)
    for word, euro in (cfg.get("extra_keywords") or {}).items():
        n = len(re.findall(r"\b" + re.escape(word.lower()) + r"\b", p.norm))
        if n:
            named_value += euro * n
            v.lines.append((f"'{word}' ×{n}", euro * n))

    # --- carte di valore con quantità -----------------------------------------------
    count = p.count
    if p.only and count:
        hits[p.only] = count       # "solo EX": tutte le carte sono ex
    hit_qty = 0
    for key, qty in sorted(hits.items(), key=lambda kv: -hit_vals.get(kv[0], 0) * kv[1]):
        if qty <= 0:
            continue
        if count:
            qty = min(qty, max(count - hit_qty - named_qty, 0))
        unit = hit_vals.get(key, 0)
        if qty and unit:
            v.lines.append((f"{_fmt_n(qty)}× {LABELS[game].get(key, key)} ({_e(unit * qty)} €)", unit * qty))
        hit_qty += qty

    # rarità nominate senza quantità: contano come UNA carta, e abbassano l'affidabilità
    for key in generic:
        unit = hit_vals.get(key, 0)
        if unit >= 0.5:
            v.lines.append((f"{LABELS[game].get(key, key)} (quantità non indicata, conto 1)", unit))
            hit_qty += 1
    if any(hit_vals.get(k, 0) >= 0.5 for k in generic):
        v.notes.append("rarità senza quantità")

    # --- il resto è "bulk" -----------------------------------------------------------
    bulk_unit = vals["bulk_vintage"] if p.vintage else vals["bulk"]
    if count:
        rest = max(count - hit_qty - named_qty, 0)
        if rest:
            v.lines.append((f"{_fmt_n(rest)} {'vintage' if p.vintage else 'comuni'} ({_e(rest * bulk_unit)} €)",
                            rest * bulk_unit))
        v.count = count
    value = sum(e for _, e in v.lines)
    # quota del valore che viene dai nomi di carte, prima dei moltiplicatori (lingua,
    # carte rovinate): prima si confrontava con il valore già ridotto e un lotto
    # giapponese o rovinato risultava "quasi tutto da nomi" anche quando non lo era
    named_share = named_value / value if value else 0.0

    # --- moltiplicatori ----------------------------------------------------------------
    mult = cfg.get("multipliers", {})
    if lang in ("japanese", "korean", "chinese"):
        value *= mult.get(lang, 1)
        v.notes.append({"japanese": "carte giapponesi", "korean": "carte coreane", "chinese": "carte cinesi"}[lang])
    if p.damaged:
        value *= mult.get("damaged", 0.6)
        v.notes.append("carte rovinate")
    v.value = round(value, 2)

    # --- affidabilità ------------------------------------------------------------------
    c = 1.0
    if not count:
        c -= 0.25
        v.notes.append("numero di carte non indicato")
    if p.count_approx:
        c -= 0.05
    if generic and any(hit_vals.get(k, 0) >= 0.5 for k in generic):
        c -= 0.2
    if p.keyword_count >= 6:
        c -= 0.2
        v.notes.append("titolo pieno di parole chiave")
    if lst.auction:
        c -= 0.1
        v.notes.append("asta: il prezzo salirà")
    if lst.shipping is None:
        c -= 0.1
        v.notes.append("spedizione non indicata")
    if lst.seller_feedback is not None and lst.seller_feedback < 10:
        c -= 0.15
        v.notes.append("venditore con pochi feedback")
    if p.other_game:
        c -= 0.1
        v.notes.append("lotto misto con altri giochi")
    if named_share > 0.7:
        c -= 0.1
        v.notes.append("valore quasi tutto da nomi di carte")
    if not hits and not named_value and not p.only:
        c -= 0.15
    v.confidence = round(max(c, 0.0), 2)

    fee = cfg["fees"]["cardmarket_pct"] / 100
    v.profit = round(v.value * (1 - fee) - v.cost, 2)
    v.ratio = round(v.value / v.cost, 2) if v.cost > 0 else 0
    return v


def is_deal(v: Valuation, cfg: dict) -> bool:
    n = cfg["notify"]
    return (not v.excluded and v.profit >= n["min_profit_eur"] and v.ratio >= n["min_ratio"]
            and v.confidence >= n["min_confidence"])
