"""Esecuzione completa: ricerca su eBay → valutazione → notifica."""
import time

import yaml

from . import parser
from .ebay import Ebay, EbayError, to_listing
from .matcher import Matcher
from .notify import Telegram, format_message
from .refdata import prices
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


def build_singles(cfg, allow_network=True):
    if not cfg.get("singles", {}).get("enabled"):
        return {}
    return {game: SinglesIndex(game, prices.get_singles(game, allow_network))
            for game, g in cfg["games"].items() if g.get("enabled")}


def looks_single(p):
    return bool(p.single) or (not p.count and bool(p.number or p.set_code))


def value_listing(p, lst, cfg, matcher=None, singles=None):
    """(valutazione, è un'occasione?) usando le regole dei lotti o delle singole."""
    if looks_single(p) and cfg.get("singles", {}).get("enabled"):
        lst.single = True
        v = evaluate_single(p, lst, cfg, singles)
        return v, is_single_deal(v, cfg)
    v = evaluate(p, lst, cfg, matcher)
    return v, is_deal(v, cfg)


def analyze(title, game, price, shipping, cfg, matcher=None, singles=None, **kw):
    from .valuation import Listing
    lst = Listing(title=title, price=price, shipping=shipping, game=game, **kw)
    p = parser.parse(title, game)
    v, deal = value_listing(p, lst, cfg, matcher, singles)
    return lst, v, deal


def run(cfg, dry_run=False, ebay=None, tg=None, state=None, matchers=None, singles=None, log=print):
    ebay = ebay or Ebay()
    tg = tg or Telegram(dry_run=dry_run)
    state = state or State()
    matchers = matchers if matchers is not None else build_matchers(cfg)
    singles = singles if singles is not None else build_singles(cfg)
    sc = cfg.get("singles", {})
    s, n = cfg["search"], cfg["notify"]
    stats = {"listings": 0, "excluded": 0, "evaluated": 0, "singles": 0, "deals": 0, "sent": 0, "errors": 0}
    reasons = {}
    deals = []
    seen_now = set()
    api_error = None

    for game, g in cfg["games"].items():
        if not g.get("enabled"):
            continue
        for mp in cfg["marketplaces"]:
            kinds = [(False, False), (True, False)]                    # (asta, singole)
            if sc.get("enabled"):
                kinds += [(False, True), (True, True)]
            for auction, single_search in kinds:
                if (auction and not s["auctions"]["enabled"]) or (not auction and not s.get("buy_it_now", True)):
                    continue
                if ebay.calls >= s.get("max_api_calls_per_run", 40):
                    log("  limite di chiamate eBay per questo giro raggiunto")
                    break
                try:
                    items = ebay.search(mp["id"], mp.get("singles_category_id", sc.get("category_id", "183454"))
                                        if single_search else mp["category_id"], g["query"], auction=auction,
                                        limit=s["limit"], max_price=s.get("max_price_eur"),
                                        max_hours_left=s["auctions"].get("max_hours_left", 12),
                                        min_price=sc.get("min_price_eur") if single_search else None)
                except EbayError as e:
                    stats["errors"] += 1
                    api_error = api_error or e
                    log(f"  ! {mp['id']} {game} {'singole' if single_search else 'lotti'} "
                        f"{'aste' if auction else 'compralo subito'}: {e}")
                    continue
                for it in items:
                    lst = to_listing(it, game, mp["id"])
                    if not lst or lst.item_id in seen_now:
                        continue
                    seen_now.add(lst.item_id)
                    stats["listings"] += 1
                    p = parser.parse(lst.title, game)
                    if parser.detect_game(p.norm, game) != game:          # un lotto Yu-Gi-Oh! trovato cercando "pokemon"
                        seen_now.discard(lst.item_id)   # lo valuta la ricerca del suo gioco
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

    deals.sort(key=lambda d: -d[0])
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
    top = sorted(reasons.items(), key=lambda kv: -kv[1])[:8]
    log("Motivi di esclusione: " + ", ".join(f"{k} {n}" for k, n in top))
    log(f"Annunci letti: {stats['listings']} · esclusi: {stats['excluded']} · valutati: {stats['evaluated']} "
        f"(di cui singole: {stats['singles']}) · "
        f"occasioni: {stats['deals']} · messaggi: {stats['sent']} · errori eBay: {stats['errors']} · "
        f"chiamate eBay: {ebay.calls}")
    return stats
