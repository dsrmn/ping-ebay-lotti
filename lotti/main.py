"""Esecuzione completa: ricerca su eBay → valutazione → notifica."""
import time

import yaml

from . import parser
from .ebay import Ebay, EbayError, to_listing
from .matcher import Matcher
from .notify import Telegram, format_message
from .refdata import prices
from .retro import Retro
from .singles import SinglesIndex, evaluate_single, is_single_deal
from .state import State
from .valuation import evaluate, is_deal

CONFIG = "config.yaml"


def load_config(path=CONFIG):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def build_matchers(cfg, allow_network=True):
    out = {}
    for game, g in cfg["games"].items():
        if g.get("enabled"):
            out[game] = Matcher(prices.get(game, allow_network), cfg.get("named_cards", {}).get("min_price_eur", 2))
    return out


def build_retro(cfg, game, allow_network=True):
    """Filtro retro + lista di ping-carte, se attivo per il gioco (games.<gioco>.retro_only)."""
    g = cfg["games"].get(game, {})
    if not g.get("enabled") or not g.get("retro_only"):
        return None
    return Retro(prices.get_retro(str(g.get("retro_until", "2014-07-31")), allow_network))


def build_singles(cfg, allow_network=True):
    if not cfg.get("singles", {}).get("enabled"):
        return {}
    return {game: SinglesIndex(game, prices.get_singles(game, allow_network), build_retro(cfg, game, allow_network))
            for game, g in cfg["games"].items() if g.get("enabled")}


LOCAL_CURRENCY = {"JP": "JPY", "US": "USD", "GB": "GBP"}


def market_label(mp):
    label = mp["id"]
    if mp.get("item_country"):
        label += f" (oggetti in {mp['item_country']})"
    return label + {"lots": " lotti", "singles": " singole"}.get(mp.get("only"), "")


def ships_to(mp):
    return mp.get("ship_to", "IT")


def lot_countries(cfg):
    """Paesi da cui si accettano i lotti spediti in Italia; None = tutti."""
    entries = [mp for mp in cfg["marketplaces"] if mp.get("only") != "singles" and ships_to(mp) == "IT"]
    return None if any(not mp.get("item_country") for mp in entries) else {mp["item_country"] for mp in entries}


def wrong_place(mp, lst, single, lots_from):
    """True se un annuncio trovato nella categoria sbagliata non rispetta i criteri su dove cercare:
    un lotto fra le singole va bene solo dai Paesi dei lotti, una singola americana fra i lotti no."""
    if single:
        return mp.get("only") == "lots" and ships_to(mp) != "IT"
    return mp.get("only") == "singles" and lots_from is not None and (
        lst.ship_to != "IT" or (lst.country or "").upper() not in lots_from)


def load_rates(cfg):
    """Cambi verso l'euro per le valute dei siti configurati (vuoto se sono tutti in euro).
    eBay.com, se la spedizione è in un altro Paese, risponde nella valuta di quel Paese (Giappone: yen)."""
    wanted = {mp.get("currency", "EUR") for mp in cfg["marketplaces"]}
    wanted |= {LOCAL_CURRENCY[ships_to(mp)] for mp in cfg["marketplaces"] if ships_to(mp) in LOCAL_CURRENCY}
    wanted = sorted(wanted - {"EUR"})
    fx = cfg.get("fx", {})
    return prices.get_fx(wanted, fx.get("fallback"), fx.get("margin_pct", 0)) if wanted else {}


def market_search(ebay, mp, category_id, query, rates, *, max_price=None, min_price=None, **kw):
    """Ricerca su un sito, con i limiti di prezzo in euro convertiti nella valuta del sito."""
    cur = mp.get("currency", "EUR")
    rate = 1 if cur == "EUR" else rates[cur]
    kw.setdefault("ship_to", ships_to(mp))
    return ebay.search(mp["id"], category_id, query, currency=cur, item_country=mp.get("item_country"),
                       max_price=round(max_price / rate, 2) if max_price else None,
                       min_price=round(min_price / rate, 2) if min_price else None, **kw)


def looks_single(p):
    return bool(p.single) or (not p.count and bool(p.number or p.set_code))


def value_listing(p, lst, cfg, matcher=None, singles=None):
    """(valutazione, è un'occasione?) usando le regole dei lotti o delle singole."""
    if looks_single(p) and cfg.get("singles", {}).get("enabled"):
        lst.single = True
        v = evaluate_single(p, lst, cfg, singles)
        return v, is_single_deal(v, cfg)
    v = evaluate(p, lst, cfg, matcher)
    retro = getattr(singles, "retro", None)
    if retro and not v.excluded:
        lst.listed = retro.cards_in(p)
        if not lst.listed and not retro.is_retro(p):
            v.excluded = "Yu-Gi-Oh!: lotto senza carte della lista né set retro"
    return v, is_deal(v, cfg)


def analyze(title, game, price, shipping, cfg, matcher=None, singles=None, **kw):
    from .valuation import Listing
    lst = Listing(title=title, price=price, shipping=shipping, game=game, **kw)
    p = parser.parse(title, game)
    v, deal = value_listing(p, lst, cfg, matcher, singles)
    return lst, v, deal


def run(cfg, dry_run=False, ebay=None, tg=None, state=None, matchers=None, singles=None, log=print, rates=None):
    ebay = ebay or Ebay()
    tg = tg or Telegram(dry_run=dry_run)
    state = state or State()
    matchers = matchers if matchers is not None else build_matchers(cfg)
    singles = singles if singles is not None else build_singles(cfg)
    rates = rates if rates is not None else load_rates(cfg)
    sc = cfg.get("singles", {})
    s, n = cfg["search"], cfg["notify"]
    stats = {"listings": 0, "excluded": 0, "evaluated": 0, "singles": 0, "deals": 0, "sent": 0, "errors": 0,
             "item_errors": 0}
    reasons = {}
    deals = []
    seen_now = set()
    api_error = None          # primo errore eBay di permessi (401/403) del giro
    lots_from = lot_countries(cfg)
    unreadable = {}

    for game, g in cfg["games"].items():
        if not g.get("enabled"):
            continue
        for mp in cfg["marketplaces"]:
            if mp.get("currency", "EUR") != "EUR" and mp["currency"] not in rates:
                log(f"  ! {market_label(mp)}: cambio {mp['currency']} non disponibile, sito saltato")
                continue
            mp_name = market_label(mp)
            singles_cat = mp.get("singles_category_id", sc.get("category_id", "183454"))
            searches = []                                          # (nome, categoria, parole, prezzo minimo)
            if mp.get("only") != "singles":
                searches.append(("lotti", mp["category_id"], g["query"], None))
                if g.get("lot_query"):
                    searches.append(("lotti fra le singole", singles_cat, g["lot_query"], None))
            if sc.get("enabled") and mp.get("only") != "lots":
                searches.append(("singole", singles_cat, g["query"], sc.get("min_price_eur")))
            for what, category, query, min_price, auction in [(*x, a) for x in searches for a in (False, True)]:
                if (auction and not s["auctions"]["enabled"]) or (not auction and not s.get("buy_it_now", True)):
                    continue
                if ebay.calls >= s.get("max_api_calls_per_run", 40):
                    log("  limite di chiamate eBay per questo giro raggiunto")
                    break
                items = []
                try:
                    for page in range(g.get("pages", 1)):
                        if page and ebay.calls >= s.get("max_api_calls_per_run", 40):
                            break
                        part = market_search(ebay, mp, category, query, rates, auction=auction, limit=s["limit"],
                                             max_price=s.get("max_price_eur"), min_price=min_price,
                                             max_hours_left=s["auctions"].get("max_hours_left", 12),
                                             **({"offset": page * s["limit"]} if page else {}))
                        items += part
                        if len(part) < s["limit"]:
                            break
                except EbayError as e:
                    stats["errors"] += 1
                    if api_error is None and getattr(e, "status", 0) in (401, 403):
                        api_error = e      # anche se prima c'è stato un errore di rete
                    log(f"  ! {market_label(mp)} {game} {what} "
                        f"{'aste' if auction else 'compralo subito'}: {e}")
                    if not items:          # le pagine già lette restano valide
                        continue
                for it in items:
                    lst = None
                    try:
                        lst = to_listing(it, game, mp["id"], rates)
                        if not lst:            # mai in silenzio: qui sparivano tutti gli annunci in yen
                            unreadable[mp_name] = unreadable.get(mp_name, 0) + 1
                            continue
                        if lst.item_id in seen_now:
                            continue
                        lst.ship_to = ships_to(mp)
                        seen_now.add(lst.item_id)
                        stats["listings"] += 1
                        p = parser.parse(lst.title, game)
                        if parser.detect_game(p.norm, game) != game:          # un lotto Yu-Gi-Oh! trovato cercando "pokemon"
                            seen_now.discard(lst.item_id)   # lo valuta la ricerca del suo gioco
                            continue
                        if wrong_place(mp, lst, looks_single(p), lots_from):
                            seen_now.discard(lst.item_id)
                            stats["excluded"] += 1
                            reasons["fuori dai Paesi scelti"] = reasons.get("fuori dai Paesi scelti", 0) + 1
                            continue
                        v, deal = value_listing(p, lst, cfg, matchers.get(game), singles.get(game))
                        if v.excluded:
                            stats["excluded"] += 1
                            reasons[v.excluded.split(",")[0]] = reasons.get(v.excluded.split(",")[0], 0) + 1
                            continue
                        stats["evaluated"] += 1
                        if lst.single:
                            stats["singles"] += 1
                        if not deal:
                            continue
                        status, old = state.check(lst.item_id, v.cost, n.get("renotify_drop_pct", 15))
                        if status:
                            deals.append((v.profit, lst, v, old if status == "drop" else None))

                    except Exception as e:     # un annuncio strano non ferma tutto il giro
                        stats["item_errors"] += 1
                        if stats["item_errors"] <= 5:
                            log(f"  ! annuncio {getattr(lst, 'item_id', '') or '?'} saltato per un errore "
                                f"inatteso: {type(e).__name__}: {e}")
    order = list(cfg["games"])                 # prima i Pokémon, poi per utile
    deals.sort(key=lambda d: (order.index(d[1].game), -d[0]))
    stats["deals"] = len(deals)
    for _, lst, v, old in deals[:n.get("max_messages_per_run", 15)]:
        if tg.send(format_message(lst, v, drop_from=old), game=lst.game, image=lst.image):
            stats["sent"] += 1
            if not dry_run:
                state.remember(lst.item_id, v.cost)
            if not dry_run:
                time.sleep(1)

    # errore di permessi eBay: avvisa su Telegram al massimo ogni 6 ore
    if api_error and getattr(api_error, "status", 0) in (401, 403) and not dry_run:
        if time.time() - state.data.get("last_api_alert", 0) > 6 * 3600:
            # la chat generale, o quella di un gioco se c'è solo quella
            chat = next((g for g in ("default", "pokemon", "yugioh") if tg.configured(g)), "default")
            if tg.send("⚠️ eBay rifiuta le ricerche (" + str(api_error.status) + "). Controlla le chiavi e "
                       "l'abilitazione della Browse API: vedi README, 'Limiti da conoscere'.", game=chat):
                state.data["last_api_alert"] = int(time.time())
    if not dry_run:
        state.save()
    for name, n_bad in unreadable.items():
        log(f"  ! {name}: {n_bad} annunci senza prezzo leggibile (valuta senza cambio?)")
    top = sorted(reasons.items(), key=lambda kv: -kv[1])[:8]
    log("Motivi di esclusione: " + ", ".join(f"{k} {n}" for k, n in top))
    log(f"Annunci letti: {stats['listings']} · esclusi: {stats['excluded']} · valutati: {stats['evaluated']} "
        f"(di cui singole: {stats['singles']}) · "
        f"occasioni: {stats['deals']} · messaggi: {stats['sent']} · errori eBay: {stats['errors']} · "
        f"chiamate eBay: {ebay.calls}"
        + (f" · annunci saltati per errori inattesi: {stats['item_errors']}" if stats["item_errors"] else ""))
    if stats["item_errors"] and stats["item_errors"] * 2 >= max(stats["listings"], 1):
        # quasi tutti gli annunci danno errore: è un problema del programma, non di un
        # annuncio strano. Il giro diventa rosso (dopo aver mandato e salvato il resto)
        raise RuntimeError(f"{stats['item_errors']} annunci su {stats['listings']} saltati per errori inattesi")
    return stats
