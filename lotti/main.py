"""Esecuzione completa: ricerca su eBay → valutazione → notifica."""
import os
import time

import yaml

from . import parser
from .ebay import Ebay, EbayError, to_listing
from .matcher import Matcher
from .notify import Telegram, format_message
from .refdata import prices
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


def analyze(title, game, price, shipping, cfg, matcher=None, **kw):
    from .valuation import Listing
    lst = Listing(title=title, price=price, shipping=shipping, game=game, **kw)
    p = parser.parse(title, game)
    return lst, evaluate(p, lst, cfg, matcher)


def run(cfg, dry_run=False, ebay=None, tg=None, state=None, matchers=None, log=print):
    ebay = ebay or Ebay()
    tg = tg or Telegram(dry_run=dry_run)
    state = state or State()
    matchers = matchers if matchers is not None else build_matchers(cfg)
    s, n = cfg["search"], cfg["notify"]
    stats = {"listings": 0, "excluded": 0, "evaluated": 0, "deals": 0, "sent": 0, "errors": 0}
    deals = []
    seen_now = set()
    api_error = None

    for game, g in cfg["games"].items():
        if not g.get("enabled"):
            continue
        for mp in cfg["marketplaces"]:
            for auction in ([False] if s.get("buy_it_now", True) else []) + ([True] if s["auctions"]["enabled"] else []):
                if ebay.calls >= s.get("max_api_calls_per_run", 40):
                    log("  limite di chiamate eBay per questo giro raggiunto")
                    break
                try:
                    items = ebay.search(mp["id"], mp["category_id"], g["query"], auction=auction,
                                        limit=s["limit"], max_price=s.get("max_price_eur"),
                                        max_hours_left=s["auctions"].get("max_hours_left", 12))
                except EbayError as e:
                    stats["errors"] += 1
                    api_error = api_error or e
                    log(f"  ! {mp['id']} {game} {'aste' if auction else 'compralo subito'}: {e}")
                    continue
                for it in items:
                    lst = to_listing(it, game, mp["id"])
                    if not lst or lst.item_id in seen_now:
                        continue
                    seen_now.add(lst.item_id)
                    stats["listings"] += 1
                    p = parser.parse(lst.title, game)
                    if p.game != game:          # un lotto Yu-Gi-Oh! trovato cercando "pokemon"
                        continue
                    v = evaluate(p, lst, cfg, matchers.get(game))
                    if v.excluded:
                        stats["excluded"] += 1
                        continue
                    stats["evaluated"] += 1
                    if not is_deal(v, cfg):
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
            tg.send("⚠️ eBay rifiuta le ricerche (" + str(api_error.status) + "). Controlla le chiavi e "
                    "l'abilitazione della Browse API: vedi README, 'Limiti da conoscere'.")
            state.data["last_api_alert"] = int(time.time())
    if not dry_run:
        state.save()
    log(f"Annunci letti: {stats['listings']} · esclusi: {stats['excluded']} · valutati: {stats['evaluated']} · "
        f"occasioni: {stats['deals']} · messaggi: {stats['sent']} · errori eBay: {stats['errors']} · "
        f"chiamate eBay: {ebay.calls}")
    return stats
