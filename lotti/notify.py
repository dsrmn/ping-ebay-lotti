"""Messaggi Telegram."""
import html
import os
import time

import requests

SITE = {"EBAY_IT": "eBay.it", "EBAY_DE": "eBay.de", "EBAY_FR": "eBay.fr", "EBAY_ES": "eBay.es",
        "EBAY_GB": "eBay.co.uk", "EBAY_AT": "eBay.at", "EBAY_BE": "eBay.be", "EBAY_NL": "eBay.nl",
        "EBAY_US": "eBay.com"}
GAME = {"pokemon": "Pokémon", "yugioh": "Yu-Gi-Oh!"}


def eur(x):
    return f"{x:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def format_message(lst, v, drop_from=None, preview=False) -> str:
    head = "⚪ Anteprima (sotto le soglie, non verrebbe inviato):" if preview else ("🔻 Ribasso" if drop_from else "🟢 Occasione")
    kind = (f"Asta · {lst.bids} offerte" + (f" · chiude tra {lst.hours_left:.0f} h" if lst.hours_left is not None else "")
            if lst.auction else "Compralo Subito")
    ship = "sped. non indicata" if lst.shipping is None else f"sped. {eur(lst.shipping)}"
    if lst.shipping_estimated:
        ship += f" (stimo {eur(v.cost - lst.price - lst.forwarding - lst.import_costs)})"
    if lst.forwarding:
        ship += f" + inoltro ≈ {eur(lst.forwarding)}"
    if lst.import_costs:
        ship += f" + import ≈ {eur(lst.import_costs)}"
    what = " · carta singola" if getattr(lst, "single", False) else ""
    lines = [f"<b>{head} {GAME.get(lst.game, lst.game)}</b>{what} · {SITE.get(lst.marketplace, lst.marketplace)} · {kind}",
             html.escape(lst.title),
             f"💶 {eur(lst.price)} + {ship} = <b>{eur(v.cost)}</b>"]
    if lst.ship_to != "IT":
        lines.append(f"📦 Spedizione a un indirizzo in {lst.ship_to}, poi inoltro in Italia")
    if drop_from:
        lines.append(f"⬇️ Prima costava {eur(drop_from)}")
    ratio = f"{v.ratio:.1f}".replace(".", ",")
    lines.append(f"📈 Valore stimato {eur(v.value)} → utile netto ≈ <b>{eur(v.profit)}</b> (×{ratio})")
    conf = f"🎯 Affidabilità stima: {v.confidence_label}"
    if v.notes:
        conf += " (" + ", ".join(v.notes[:5]) + ")"
    lines.append(html.escape(conf))
    if v.lines:
        parts = ([f"{v.count:,} carte".replace(",", ".")] if v.count and v.count > 1 else []) + [d for d, _ in v.lines]
        lines.append("🃏 " + html.escape(" · ".join(parts)))
    if lst.listed:
        lines.append("📋 Nella tua lista: " + html.escape(", ".join(x.title() if x.islower() else x for x in lst.listed[:6])))
    seller = []
    if lst.seller_pct is not None:
        seller.append(f"{lst.seller_pct:.1f}%".replace(".", ","))
    if lst.seller_feedback is not None:
        seller.append(f"({lst.seller_feedback:,})".replace(",", "."))
    if lst.country:
        seller.append(f"· spedisce da {lst.country}")
    if seller:
        lines.append("⭐ Venditore " + html.escape(" ".join(seller)))
    if lst.url:
        lines.append(f'🔗 <a href="{html.escape(lst.url, quote=True)}">Apri su eBay</a>')
    return "\n".join(lines)


class Telegram:
    def __init__(self, token=None, chats=None, dry_run=False):
        self.token = token or os.environ.get("TELEGRAM_BOT_TOKEN")
        default = os.environ.get("TELEGRAM_CHAT_ID")
        self.chats = chats or {
            "pokemon": os.environ.get("TELEGRAM_CHAT_ID_POKEMON") or default,
            "yugioh": os.environ.get("TELEGRAM_CHAT_ID_YUGIOH") or default,
            "default": default,
        }
        self.dry_run = dry_run

    def configured(self, game="default"):
        return bool(self.token and self.chats.get(game))

    def send(self, text, game="default", image=None, _retries=2):
        if self.dry_run or not self.configured(game):
            print("---- messaggio (non inviato) ----\n" + text + "\n")
            # senza token o chat il messaggio NON è partito: rispondere True farebbe
            # segnare l'occasione come già avvisata e non arriverebbe mai
            return self.dry_run
        base = f"https://api.telegram.org/bot{self.token}/"
        chat = self.chats.get(game)
        try:
            if image and len(text) <= 1024:
                r = requests.post(base + "sendPhoto", data={"chat_id": chat, "photo": image, "caption": text,
                                                            "parse_mode": "HTML"}, timeout=30)
                if r.ok:
                    return True
            r = requests.post(base + "sendMessage", data={"chat_id": chat, "text": text, "parse_mode": "HTML",
                                                          "disable_web_page_preview": "true"}, timeout=30)
            if r.status_code == 429 and _retries > 0:
                # troppi messaggi: aspetta quanto chiede Telegram (al massimo 60 s) e riprova,
                # ma non all'infinito
                try:
                    wait = float(r.json().get("parameters", {}).get("retry_after", 5))
                except (ValueError, TypeError, AttributeError):
                    wait = 5
                time.sleep(min(max(wait, 1), 60))
                return self.send(text, game, None, _retries - 1)
            if not r.ok:
                print(f"  ! Telegram: {r.status_code} {r.text[:200]}")
            return r.ok
        except requests.RequestException as e:
            print(f"  ! Telegram non raggiungibile: {e}")
            return False
