"""eBay Browse API: token dell'applicazione e ricerca delle inserzioni.

Documentazione: https://developer.ebay.com/api-docs/buy/browse/resources/item_summary/methods/search
"""
import base64
import os
import time
from urllib.parse import quote
from datetime import datetime, timedelta, timezone

import requests

from .valuation import Listing

TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
SCOPE = "https://api.ebay.com/oauth/api_scope"
COUNTRY = {"EBAY_IT": "IT", "EBAY_DE": "DE", "EBAY_FR": "FR", "EBAY_ES": "ES", "EBAY_GB": "GB",
           "EBAY_AT": "AT", "EBAY_BE": "BE", "EBAY_NL": "NL"}


class EbayError(Exception):
    def __init__(self, status, text):
        super().__init__(f"eBay {status}: {text[:300]}")
        self.status = status


class Ebay:
    def __init__(self, client_id=None, client_secret=None, postal_code=None, session=None):
        self.client_id = client_id or os.environ.get("EBAY_CLIENT_ID")
        self.client_secret = client_secret or os.environ.get("EBAY_CLIENT_SECRET")
        self.postal_code = postal_code or os.environ.get("DELIVERY_POSTAL_CODE")
        self.s = session or requests.Session()
        self._token, self._token_exp = None, 0
        self.calls = 0

    def token(self):
        if self._token and time.time() < self._token_exp - 60:
            return self._token
        if not self.client_id or not self.client_secret:
            raise EbayError(0, "EBAY_CLIENT_ID / EBAY_CLIENT_SECRET mancanti")
        auth = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
        try:
            r = self.s.post(TOKEN_URL, headers={"Authorization": f"Basic {auth}",
                                                "Content-Type": "application/x-www-form-urlencoded"},
                            data={"grant_type": "client_credentials", "scope": SCOPE}, timeout=30)
        except requests.RequestException as e:
            raise EbayError(0, f"rete non raggiungibile ({type(e).__name__})") from e
        if not r.ok:
            raise EbayError(r.status_code, r.text)
        # una risposta inattesa (pagina HTML, campi mancanti) salta le ricerche
        # di questo giro come gli altri errori eBay, invece di fermare il programma
        try:
            d = r.json()
            self._token, self._token_exp = d["access_token"], time.time() + int(d.get("expires_in", 7200))
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise EbayError(r.status_code, "token eBay non leggibile") from e
        return self._token

    def search(self, marketplace, category_id, query, *, auction=False, limit=200, max_price=None,
               max_hours_left=12, min_price=None, item_country=None, currency="EUR", ship_to="IT",
               offset=0):
        """Inserzioni più recenti (Compralo Subito) o in scadenza (aste), come dict eBay.
        item_country: solo oggetti che si trovano in quel Paese e spediti in ship_to."""
        filters = ["buyingOptions:{AUCTION}" if auction else "buyingOptions:{FIXED_PRICE}"]
        if max_price or min_price:
            filters.append(f"price:[{min_price or ''}..{max_price or ''}],priceCurrency:{currency}")
        if item_country:
            filters.append(f"itemLocationCountry:{item_country},deliveryCountry:{ship_to}")
        if auction:
            end = (datetime.now(timezone.utc) + timedelta(hours=max_hours_left)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            filters.append(f"itemEndDate:[..{end}]")
        params = {"q": query, "category_ids": category_id, "limit": min(limit, 200),
                  "sort": "endingSoonest" if auction else "newlyListed", "filter": ",".join(filters)}
        abroad = ship_to != "IT"             # la spedizione va calcolata verso quel Paese, non al tuo CAP
        if offset:
            params["offset"] = offset
        ctx = f"country={ship_to if abroad else COUNTRY.get(marketplace, 'IT')}"
        if self.postal_code and not abroad:
            ctx += f",zip={self.postal_code}"
        headers = {"Authorization": f"Bearer {self.token()}", "X-EBAY-C-MARKETPLACE-ID": marketplace,
                   "X-EBAY-C-ENDUSERCTX": "contextualLocation=" + quote(ctx, safe=""), "Accept-Language": "it-IT"}
        self.calls += 1
        # una connessione caduta o lenta (o una risposta non JSON) diventa un errore
        # eBay come gli altri: si salta solo questa ricerca, non tutto il giro
        try:
            r = self.s.get(SEARCH_URL, params=params, headers=headers, timeout=30)
        except requests.RequestException as e:
            raise EbayError(0, f"rete non raggiungibile ({type(e).__name__})") from e
        if not r.ok:
            raise EbayError(r.status_code, r.text)
        try:
            return r.json().get("itemSummaries", []) or []
        except (ValueError, AttributeError) as e:
            raise EbayError(r.status_code, "risposta non leggibile") from e


def _int(value):
    """Numero intero da un campo eBay; None se manca o non è un numero
    (un valore strano non deve fermare tutto il giro)."""
    try:
        return int(float(value)) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _money(obj):
    try:
        return float(obj.get("value")) if obj else None
    except (TypeError, ValueError):
        return None


def to_listing(item: dict, game: str, marketplace: str, rates: dict | None = None) -> Listing | None:
    """Converte un risultato eBay in Listing, con gli importi in euro. rates: {"USD": euro per dollaro}.
    None se manca il prezzo o non si conosce il cambio della valuta."""
    rates = {**(rates or {}), "EUR": 1.0}
    auction = "AUCTION" in (item.get("buyingOptions") or []) and "FIXED_PRICE" not in (item.get("buyingOptions") or [])
    price_obj = item.get("currentBidPrice") if auction and item.get("currentBidPrice") else item.get("price")
    if not price_obj or price_obj.get("currency") not in rates:
        return None
    price = _money(price_obj)
    if price is None:
        return None
    price = round(price * rates[price_obj["currency"]], 2)
    shipping = None
    for opt in item.get("shippingOptions") or []:
        cost = opt.get("shippingCost")
        if cost and cost.get("currency") in rates:
            val = _money(cost)
            if val is not None:
                val = round(val * rates[cost["currency"]], 2)
                shipping = val if shipping is None else min(shipping, val)
        elif opt.get("shippingCostType") == "FREE":
            shipping = 0.0
    hours_left = None
    if item.get("itemEndDate"):
        try:
            end = datetime.fromisoformat(item["itemEndDate"].replace("Z", "+00:00"))
            hours_left = max((end - datetime.now(timezone.utc)).total_seconds() / 3600, 0)
        except ValueError:
            pass
    seller = item.get("seller") or {}
    try:
        pct = float(seller.get("feedbackPercentage")) if seller.get("feedbackPercentage") else None
    except (TypeError, ValueError):
        pct = None
    return Listing(
        title=item.get("title") or "", price=price, shipping=shipping, game=game, auction=auction,
        bids=_int(item.get("bidCount")) or 0, hours_left=hours_left,
        seller=seller.get("username", ""), seller_feedback=_int(seller.get("feedbackScore")), seller_pct=pct,
        country=(item.get("itemLocation") or {}).get("country", ""), marketplace=marketplace,
        url=item.get("itemWebUrl", ""), image=(item.get("image") or {}).get("imageUrl", ""),
        item_id=item.get("itemId", ""),
    )
