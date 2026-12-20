"""Prezzi di riferimento (Cardmarket) delle singole carte, con copia salvata in cache.

- Pokémon: dal repository pubblico ping-pokemon (indice carte + prezzi minimi Cardmarket
  scaricati ogni giorno da TCGdex). Solo nomi "premium" (ex, GX, V, VMAX, VSTAR…): i nomi
  semplici come "Pikachu" esistono in centinaia di versioni e non dicono nulla sul valore.
  Per ogni nome si usa il 25° percentile dei prezzi delle sue versioni, cioè una cifra
  vicina alla versione economica.
- Yu-Gi-Oh!: da YGOPRODeck (prezzo Cardmarket della versione più economica), nomi in
  inglese e italiano.

Se la rete non risponde si usa l'ultima copia salvata in lotti/refdata/cache/.
"""
import json
import os
import re
import statistics
import time

import requests

from ..parser import normalize

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")
MAX_AGE_H = 30

PINGPOKEMON_RAW = "https://raw.githubusercontent.com/dsrmn/ping-pokemon/main/"
YGOPRODECK = "https://db.ygoprodeck.com/api/v7/cardinfo.php"
PREMIUM_POKEMON = re.compile(r"\b(ex|gx|v|vmax|vstar|v-union|break|lv\.? ?x|prime|legend|star|δ)$")


def _cache_path(game):
    return os.path.join(CACHE_DIR, f"{game}_prices.json")


def _save(game, prices):
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(_cache_path(game), "w", encoding="utf-8") as f:
        json.dump({"updated": int(time.time()), "prices": prices}, f, ensure_ascii=False,
                  separators=(",", ":"), sort_keys=True)


def load_cached(game):
    try:
        with open(_cache_path(game), encoding="utf-8") as f:
            d = json.load(f)
        return d.get("prices", {}), d.get("updated", 0)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}, 0


def _quantile_low(values, q=0.25):
    v = sorted(values)
    if len(v) == 1:
        return v[0]
    return statistics.quantiles(v, n=4, method="inclusive")[0] if q == 0.25 else v[0]


def build_pokemon(index, prices):
    """{nome normalizzato: prezzo} dalle strutture di ping-pokemon."""
    by_name = {}
    cards = prices.get("cards", prices)
    for exp in index.get("expansions", {}).values():
        for bp_id, bp in exp.get("blueprints", {}).items():
            name = normalize(bp.get("name") or "")
            cm = cards.get(bp_id) or {}
            low = cm.get("low")
            if not name or not low or not PREMIUM_POKEMON.search(name):
                continue
            by_name.setdefault(name, []).append(float(low))
    return {n: round(_quantile_low(v), 2) for n, v in by_name.items()}


def build_yugioh(cards_en, cards_it=None):
    out = {}
    names_by_id = {}
    for c in cards_en:
        price = None
        for p in c.get("card_prices") or []:
            try:
                price = float(p.get("cardmarket_price") or 0) or None
            except (TypeError, ValueError):
                price = None
        if not price:
            continue
        n = normalize(c.get("name", ""))
        if n:
            out[n] = min(out.get(n, price), price)
            names_by_id[c.get("id")] = out[n]
    for c in cards_it or []:
        price = names_by_id.get(c.get("id"))
        n = normalize(c.get("name", ""))
        if price and n and n not in out:
            out[n] = price
    return out


def refresh(game, session=None, timeout=60):
    """Scarica i prezzi e aggiorna la cache. Ritorna (prezzi, messaggio)."""
    s = session or requests.Session()
    if game == "pokemon":
        idx = s.get(PINGPOKEMON_RAW + "cards_index.json", timeout=timeout)
        pr = s.get(PINGPOKEMON_RAW + "cardmarket_prices.json", timeout=timeout)
        idx.raise_for_status()
        pr.raise_for_status()
        prices = build_pokemon(idx.json(), pr.json())
    else:
        en = s.get(YGOPRODECK, timeout=timeout)
        en.raise_for_status()
        it = None
        try:
            r = s.get(YGOPRODECK, params={"language": "it"}, timeout=timeout)
            if r.ok:
                it = r.json().get("data", [])
        except requests.RequestException:
            pass
        prices = build_yugioh(en.json().get("data", []), it)
    if len(prices) < 100:
        raise RuntimeError(f"troppi pochi prezzi {game}: {len(prices)}")
    _save(game, prices)
    return prices, f"{game}: {len(prices)} nomi con prezzo"


def get(game, allow_network=True):
    """Prezzi del gioco: cache se recente, altrimenti rete, altrimenti cache vecchia."""
    cached, updated = load_cached(game)
    if cached and time.time() - updated < MAX_AGE_H * 3600:
        return cached
    if allow_network:
        try:
            return refresh(game)[0]
        except Exception as e:  # rete giù: si va avanti con quello che c'è
            print(f"  ! prezzi {game} non aggiornati ({e}); uso la copia salvata")
    return cached
