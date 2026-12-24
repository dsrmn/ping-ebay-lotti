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
ECB_RATES = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
PINGCARTE_RAW = "https://raw.githubusercontent.com/dsrmn/ping-carte/"
PREMIUM_POKEMON = re.compile(r"\b(ex|gx|v|vmax|vstar|v-union|break|lv\.? ?x|prime|legend|star|δ)$")


def _cache_path(game):
    return os.path.join(CACHE_DIR, f"{game}_prices.json" if "_" not in game else f"{game}.json")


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


def norm_number(num):
    """'126/100' -> '126', '007' -> '7', 'TG05' -> 'tg5'."""
    if not num:
        return None
    n = str(num).split("/")[0].strip().lower()
    m = re.match(r"^([a-z]*)0*(\d+)([a-z]*)$", n)
    return f"{m.group(1)}{int(m.group(2))}{m.group(3)}" if m else (n or None)


def build_pokemon_singles(index, prices):
    """{"nome|numero": [[minimo Cardmarket, lingua TCGdex, espansione], ...]} per ogni carta con prezzo."""
    out = {}
    cards = prices.get("cards", prices)
    for exp in index.get("expansions", {}).values():
        for bp_id, bp in exp.get("blueprints", {}).items():
            cm = cards.get(bp_id) or {}
            num = norm_number(bp.get("number"))
            name = normalize(bp.get("name") or "")
            if not cm.get("low") or not num or not name:
                continue
            out.setdefault(f"{name}|{num}", []).append([round(float(cm["low"]), 2), cm.get("lang", "en"),
                                                         exp.get("name", "")])
    return out


def build_yugioh_sets(cards_en):
    """{"BOSH-047": [nome, prezzo USD TCGplayer, rarità]} dal codice di stampa, senza regione.
    Se la stessa stampa esiste in più rarità si tiene il prezzo più basso."""
    out = {}
    for c in cards_en:
        for st in c.get("card_sets") or []:
            m = re.match(r"^([A-Z0-9]{2,5})-[A-Z]{0,2}(\d{3})$", str(st.get("set_code", "")).upper())
            try:
                usd = float(st.get("set_price") or 0)
            except (TypeError, ValueError):
                usd = 0
            if not m or usd <= 0:
                continue
            key = f"{m.group(1)}-{m.group(2)}"
            if key not in out or usd < out[key][1]:
                out[key] = [c.get("name", ""), round(usd, 2), st.get("set_rarity", "")]
    return out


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
        idx_j, pr_j = idx.json(), pr.json()
        prices = build_pokemon(idx_j, pr_j)
        _save("pokemon_singles", build_pokemon_singles(idx_j, pr_j))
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
        data_en = en.json().get("data", [])
        prices = build_yugioh(data_en, it)
        _save("yugioh_sets", build_yugioh_sets(data_en))
    if len(prices) < 100:
        raise RuntimeError(f"troppi pochi prezzi {game}: {len(prices)}")
    _save(game, prices)
    return prices, f"{game}: {len(prices)} nomi con prezzo"


def get_singles(game, allow_network=True):
    """Riferimenti per le carte singole: Pokémon per nome+numero, Yu-Gi-Oh! per codice di stampa."""
    key = "pokemon_singles" if game == "pokemon" else "yugioh_sets"
    get(game, allow_network)            # aggiorna anche questa cache se è vecchia
    refs, _ = load_cached(key)
    if not refs and allow_network:      # cache dei prezzi presente ma senza questa parte: riscarica
        try:
            refresh(game)
            refs, _ = load_cached(key)
        except Exception as e:
            print(f"  ! riferimenti singole {game} non disponibili ({e})")
    return refs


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


def parse_ecb(xml):
    """{"USD": euro per 1 dollaro, ...} dal listino giornaliero BCE (che dà valuta per 1 euro)."""
    pairs = re.findall(r"""currency=['"]([A-Z]{3})['"]\s+rate=['"]([\d.]+)['"]""", xml)
    return {cur: round(1 / float(rate), 6) for cur, rate in pairs if float(rate) > 0}


def get_fx(currencies, fallback, margin_pct=0, session=None):
    """Euro per unità di ogni valuta: cambio BCE del giorno (cache, poi config se la rete è giù),
    aumentato del margine che eBay o la carta applicano sulla conversione."""
    rates, updated = load_cached("fx_rates")
    if any(c not in rates for c in currencies) or time.time() - updated >= MAX_AGE_H * 3600:
        try:
            r = (session or requests).get(ECB_RATES, timeout=30)
            r.raise_for_status()
            fresh = parse_ecb(r.text)
            if any(c not in fresh for c in currencies):
                raise RuntimeError("listino BCE incompleto")
            rates = {c: fresh[c] for c in currencies}
            _save("fx_rates", rates)
        except Exception as e:  # rete giù: ultima copia, poi il valore di config
            print(f"  ! cambio non aggiornato ({e}); uso l'ultimo disponibile")
    rates = {**(fallback or {}), **rates}
    return {c: rates[c] * (1 + margin_pct / 100) for c in currencies if c in rates}


def get_retro(retro_until, allow_network=True, session=None):
    """Lista, set e prezzi retro Yu-Gi-Oh! da ping-carte: cache se recente, altrimenti rete, altrimenti cache."""
    from ..retro import build
    data, updated = load_cached("yugioh_retro")
    if data.get("until") == retro_until and time.time() - updated < MAX_AGE_H * 3600:
        return data
    if allow_network:
        try:
            parts = []
            for path in ("main/config.json", "main/cards_index.json", "stato/price_history.json"):
                r = (session or requests).get(PINGCARTE_RAW + path, timeout=60)
                r.raise_for_status()
                parts.append(r.json())
            fresh = {**build(*parts, retro_until), "until": retro_until}
            if len(fresh["names"]) < 20 or len(fresh["prints"]) < 100:
                raise RuntimeError("dati di ping-carte incompleti")
            _save("yugioh_retro", fresh)
            return fresh
        except Exception as e:
            print(f"  ! lista retro di ping-carte non aggiornata ({e}); uso la copia salvata")
    return data
