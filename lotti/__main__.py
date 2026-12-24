"""Comandi:

  python -m lotti run [--dry-run]      un giro completo (eBay → valutazione → Telegram)
  python -m lotti check                verifica chiavi, siti eBay, Telegram, poi un giro a secco
  python -m lotti analyze "titolo" --game pokemon --price 30 [--shipping 5] [--show-message] [--send]
  python -m lotti refresh              aggiorna i prezzi di riferimento (YGOPRODeck, ping-pokemon)
"""
import argparse
import os
import sys

from . import main as m
from .notify import Telegram, format_message
from .refdata import prices
from .valuation import is_deal


def cmd_analyze(a, cfg):
    matchers = m.build_matchers(cfg, allow_network=not a.offline)
    mt = matchers.get(a.game)
    n_names = sum(len(v) for v in mt.by_first.values()) if mt else 0
    print(f"Prezzi di riferimento {a.game}: {n_names} nomi di carte da almeno "
          f"{cfg.get('named_cards', {}).get('min_price_eur', 2)} €")
    singles = m.build_singles(cfg, allow_network=not a.offline)
    lst, v, deal = m.analyze(a.title, a.game, a.price, a.shipping, cfg, matchers.get(a.game), singles.get(a.game),
                             auction=a.auction, seller_feedback=a.feedback, country=a.country)
    if lst.single:
        print("Tipo: carta singola")
    print(f"Titolo: {a.title}")
    if v.excluded:
        print(f"Scartato: {v.excluded}")
        return 0
    print(f"Costo: {v.cost:.2f} €  ·  Valore stimato: {v.value:.2f} €  ·  Utile netto: {v.profit:.2f} €  ·  "
          f"×{v.ratio:.2f}  ·  Affidabilità: {v.confidence_label} ({v.confidence:.2f})")
    for d, e in v.lines:
        print(f"  - {d}")
    if v.notes:
        print("  Note: " + ", ".join(v.notes))
    print("Esito: " + ("OCCASIONE, verrebbe notificata" if deal else "non notificata (sotto le soglie)"))
    if a.show_message or a.send:
        msg = format_message(lst, v, preview=not deal)
        if a.send:
            ok = Telegram().send(msg, game=a.game)
            print("Inviato su Telegram" if ok else "Invio su Telegram non riuscito")
        else:
            print("\n" + msg)
    return 0


def cmd_check(cfg):
    from .ebay import Ebay, EbayError, to_listing
    ok = True
    print("== Chiavi")
    for name in ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET", "TELEGRAM_BOT_TOKEN"):
        print(f"  {name}: {'presente' if os.environ.get(name) else 'MANCANTE'}")
        ok &= bool(os.environ.get(name))
    tg = Telegram()
    print(f"  chat Telegram: {'ok' if tg.configured('pokemon') or tg.configured('yugioh') else 'MANCANTE'}")
    print("== Prezzi di riferimento")
    for game in ("pokemon", "yugioh"):
        try:
            print("  " + prices.refresh(game)[1])
        except Exception as e:
            cached, _ = prices.load_cached(game)
            print(f"  {game}: non aggiornati ({e}); copia salvata: {len(cached)} nomi")
    retro = m.build_retro(cfg, "yugioh")
    if retro:
        print(f"  yugioh retro (ping-carte): {len(retro.prints)} stampe con prezzo, {len(retro.sets)} set")
        ok &= bool(retro.prints)
    print("== eBay")
    eb = Ebay()
    try:
        eb.token()
        print("  token: ok")
        rates = m.load_rates(cfg)
        for cur, rate in rates.items():
            print(f"  cambio: 1 {cur} = {rate:.4f} € (margine incluso)")
        for mp in cfg["marketplaces"]:
            if mp.get("currency", "EUR") != "EUR" and mp["currency"] not in rates:
                ok = False
                print(f"  {m.market_label(mp)}: cambio {mp['currency']} non disponibile")
                continue
            for game, g in cfg["games"].items():
                if g.get("enabled"):
                    items = m.market_search(eb, mp, mp["category_id"], g["query"], rates, limit=200)
                    if g.get("lot_query"):
                        extra = m.market_search(eb, mp, cfg.get("singles", {}).get("category_id", "183454"),
                                                g["lot_query"], rates, limit=200)
                        print(f"  {m.market_label(mp)} {game}, lotti fra le singole: {len(extra)} annunci; es. "
                              + " | ".join(x.get("title", "")[:60] for x in extra[:3]))
                    found = [x for x in (to_listing(it, game, mp["id"], rates) for it in items) if x]
                    if items and len(found) < len(items) / 2:
                        ok = False
                        print(f"  ERRORE: {len(items) - len(found)} annunci senza prezzo leggibile, valute: "
                              + ", ".join(sorted({(x.get("price") or {}).get("currency", "?") for x in items})))
                    places = sorted({x.country or "?" for x in found})
                    if found:
                        x, raw = found[0], items[0].get("price") or {}
                        print(f"    es. {raw.get('value')} {raw.get('currency')} = {x.price:.2f} €")
                    print(f"  {m.market_label(mp)} {game}: {len(items)} annunci, senza spedizione indicata "
                          f"{sum(x.shipping is None for x in found)}, da {', '.join(places)}")
    except EbayError as e:
        ok = False
        print(f"  ERRORE: {e}")
        if e.status in (401, 403):
            print("  -> chiavi sbagliate o Browse API non abilitata per il tuo keyset (vedi README)")
    print("== Telegram")
    if tg.configured("default") or tg.configured("pokemon"):
        sent = tg.send("✅ ping-ebay-lotti: messaggio di prova", game="pokemon")
        print("  messaggio di prova: " + ("inviato" if sent else "NON inviato"))
        ok &= sent
    if ok:
        print("== Giro a secco (occasioni stampate qui, non inviate)")
        eb.calls = 0          # le chiamate della verifica non contano nel limite del giro
        m.run(cfg, dry_run=True, ebay=eb, rates=rates)
    print("Esito: " + ("tutto OK" if ok else "ci sono problemi, vedi sopra"))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lotti")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dry-run", action="store_true")
    sub.add_parser("check")
    sub.add_parser("refresh")
    an = sub.add_parser("analyze")
    an.add_argument("title")
    an.add_argument("--game", choices=["pokemon", "yugioh"], default="pokemon")
    an.add_argument("--price", type=float, required=True)
    an.add_argument("--shipping", type=float, default=0.0)
    an.add_argument("--auction", action="store_true")
    an.add_argument("--feedback", type=int, default=None)
    an.add_argument("--country", default="IT", help="Paese del venditore (per dedurre la lingua e i costi d'importazione)")
    an.add_argument("--show-message", action="store_true")
    an.add_argument("--send", action="store_true", help="manda il messaggio su Telegram")
    an.add_argument("--offline", action="store_true", help="usa solo i prezzi salvati")
    an.add_argument("--config", default=m.CONFIG)
    a = ap.parse_args(argv)
    cfg = m.load_config(getattr(a, "config", m.CONFIG))
    if a.cmd == "analyze":
        return cmd_analyze(a, cfg)
    if a.cmd == "refresh":
        for game in ("pokemon", "yugioh"):
            print(prices.refresh(game)[1])
        return 0
    if a.cmd == "check":
        return cmd_check(cfg)
    m.run(cfg, dry_run=a.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
