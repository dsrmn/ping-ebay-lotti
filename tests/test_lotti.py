import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from lotti import main as m  # noqa: E402
from lotti.ebay import EbayError, to_listing  # noqa: E402
from lotti.matcher import Matcher  # noqa: E402
from lotti.notify import format_message  # noqa: E402
from lotti.parser import normalize, parse, parse_count  # noqa: E402
from lotti.refdata.prices import build_pokemon, build_yugioh  # noqa: E402
from lotti.state import State  # noqa: E402
from lotti.valuation import Listing, evaluate, is_deal  # noqa: E402

CFG = m.load_config(os.path.join(ROOT, "config.yaml"))
POKE = Matcher({"charizard ex": 40.0, "mew ex": 8.0, "umbreon vmax": 120.0, "pikachu ex": 0.8, "giratina v": 0.4})
YGO = Matcher({"blue-eyes white dragon": 6.0, "dark magician girl": 12.0, "pot of greed": 0.3})


def ev(title, price, ship=0.0, game="pokemon", matcher=None, **kw):
    lst = Listing(title=title, price=price, shipping=ship, game=game, **kw)
    return evaluate(parse(title, game), lst, CFG, matcher)


@pytest.fixture(autouse=True)
def fixed_rates(monkeypatch):
    """Niente rete nei test: cambio fisso."""
    monkeypatch.setattr(m, "load_rates", lambda cfg: {"USD": 0.9})


# --- conteggio -------------------------------------------------------------------
@pytest.mark.parametrize("title,count,approx", [
    ("Lotto 500 carte pokemon", 500, False),
    ("Konvolut 200x Pokemon Karten", 200, False),
    ("Lot of 50 cards yugioh", 50, False),
    ("200+ card lot pokemon", 200, True),
    ("Collezione 1.500 carte Pokemon", 1500, False),
    ("Lotto circa 300 carte pokemon", 300, True),
    ("Lot 1000 cartes pokemon", 1000, False),
    ("Lote 250 cartas pokemon", 250, False),
    ("Pokemon carte lotto 2023 nuove", None, False),
    ("Raccolta carte pokemon", None, False),
])
def test_count(title, count, approx):
    c, a, _ = parse_count(normalize(title))
    assert c == count
    if count:
        assert a == approx


# --- rarità ----------------------------------------------------------------------
def test_hits_with_quantities():
    p = parse("Collezione 1500 carte pokemon con 40 ex 15 full art 5 alt art", "pokemon")
    assert p.hits == {"alt_art": 5, "full_art": 15, "ex": 40}


def test_generic_and_only():
    p = parse("Konvolut 200 Pokemon Karten Holo GX V", "pokemon")
    assert p.hits == {} and set(p.generic_hits) == {"holo", "gx", "v"}
    assert parse("200+ card lot pokemon solo EX", "pokemon").only == "ex"


def test_yugioh_hits():
    p = parse("Lot of 50 cards Yugioh 3x Ghost Rare 10 secret 1st edition", "yugioh")
    assert p.hits == {"ghost": 3, "secret": 10} and "first_ed" in p.generic_hits


def test_total_is_not_a_hit_quantity():
    p = parse("Lotto 500 carte holo pokemon", "pokemon")
    assert p.hits == {} and p.generic_hits == ["holo"]


# --- esclusioni e segnali ----------------------------------------------------------
@pytest.mark.parametrize("title,reason", [
    ("Lotto 50 carte pokemon proxy gold metal", "falsi"),
    ("100 codici online pokemon tcg live", "codici"),
    ("Raccoglitore vuoto pokemon 9 tasche", "accessori"),
    ("Mystery box pokemon fino a 10 ex garantite", "mystery"),
    ("Pokemon Booster Box Evoluzioni Prismatiche sigillato", "sigillato"),
    ("Pokemon Display 36 buste Scarlatto e Violetto", "sigillato"),
])
def test_exclusions(title, reason):
    v = ev(title, 20)
    assert v.excluded and reason in v.excluded


def test_language_and_damage_multipliers():
    base = ev("Lotto 1000 carte pokemon con 20 ex", 5).value
    jp = ev("Lotto 1000 carte pokemon giapponesi con 20 ex", 5).value
    worn = ev("Lotto 1000 carte pokemon rovinate con 20 ex", 5).value
    assert jp == pytest.approx(base * 0.75, abs=0.02) and worn == pytest.approx(base * 0.6, abs=0.02)


def test_vintage_bulk():
    modern = ev("Lotto 500 carte pokemon", 5).value
    vintage = ev("Lotto 500 carte pokemon set base wotc", 5).value
    assert modern == 10.0 and vintage == 125.0


# --- valore, utile, affidabilità -----------------------------------------------------
def test_readme_example():
    v = ev("Collezione 1500 carte pokemon con 40 ex 15 full art 5 alt art", 90, 5)
    # 5×20 + 15×4 + 40×1 + 1440×0,02 = 228,80
    assert v.value == 228.8 and v.cost == 95
    assert v.profit == round(228.8 * 0.95 - 95, 2) and v.confidence_label == "alta"
    assert is_deal(v, CFG)


def test_no_count_lowers_confidence():
    v = ev("Carte pokemon holo gx v", 10)
    assert v.confidence < 0.5 and not is_deal(v, CFG)


def test_hits_capped_by_count():
    v = ev("Lotto 10 carte pokemon 40 ex", 5)
    assert sum(e for _, e in v.lines) == pytest.approx(10 * 1.0)


def test_auction_and_new_seller_lower_confidence():
    a = ev("Lotto 1500 carte pokemon con 40 ex", 20, 5, auction=True, seller_feedback=3)
    assert "asta: il prezzo salirà" in a.notes and "venditore con pochi feedback" in a.notes
    assert a.confidence == pytest.approx(0.75)


def test_shipping_unknown():
    v = ev("Lotto 500 carte pokemon con 10 ex", 10, None)
    assert v.cost == 10 and "spedizione non indicata" in v.notes


# --- carte nominate ---------------------------------------------------------------
def test_named_cards_pokemon():
    v = ev("Lotto 100 carte pokemon con Charizard ex e Umbreon VMAX", 30, 5, matcher=POKE)
    names = [d for d, _ in v.lines]
    assert any("Charizard Ex" in d for d in names) and any("Umbreon Vmax" in d for d in names)
    # 40×0,8 + 120×0,8 + 98 comuni × 0,02 ; la parola "ex" non viene contata due volte
    assert v.value == pytest.approx(32 + 96 + 98 * 0.02, abs=0.01)
    assert "valore quasi tutto da nomi di carte" in v.notes


def test_named_share_before_language_multiplier():
    # 32 € dal nome su ~53,6 € (60%): non è "quasi tutto da nomi", nemmeno se le
    # carte sono giapponesi (prima il valore ridotto ×0,75 faceva salire la quota all'80%)
    for title in ("Lotto 100 carte pokemon con 20 ex e Charizard ex",
                  "Lotto 100 carte pokemon giapponesi con 20 ex e Charizard ex",
                  "Lotto 100 carte pokemon rovinate con 20 ex e Charizard ex"):
        v = ev(title, 10, 5, matcher=POKE)
        assert any("Charizard" in d for d, _ in v.lines)
        assert "valore quasi tutto da nomi di carte" not in v.notes, title


def test_cheap_names_ignored():
    v = ev("Lotto 100 carte pokemon Pikachu ex Giratina V", 5, matcher=POKE)
    assert not any("Pikachu" in d for d, _ in v.lines)


def test_named_quantity():
    v = ev("Lotto 60 carte yugioh 3x Blue-Eyes White Dragon", 5, game="yugioh", matcher=YGO)
    assert any(d.startswith("3× Blue-Eyes") for d, _ in v.lines)


def test_extra_keywords():
    cfg = dict(CFG, extra_keywords={"charizard": 8})
    lst = Listing(title="lotto 100 carte pokemon charizard", price=5, game="pokemon")
    v = evaluate(parse(lst.title, "pokemon"), lst, cfg)
    assert any("'charizard'" in d for d, _ in v.lines)


# --- prezzi di riferimento ----------------------------------------------------------
def test_build_pokemon_quantile_and_premium_only():
    idx = {"expansions": {"1": {"blueprints": {"1": {"name": "Charizard ex"}, "2": {"name": "Charizard ex"},
                                                "3": {"name": "Charizard ex"}, "4": {"name": "Charizard ex"},
                                                "5": {"name": "Pikachu"}}}}}
    pr = {"cards": {"1": {"low": 3}, "2": {"low": 5}, "3": {"low": 40}, "4": {"low": 120}, "5": {"low": 50}}}
    out = build_pokemon(idx, pr)
    assert "pikachu" not in out and 3 < out["charizard ex"] < 40


def test_build_yugioh_min_and_italian_names():
    en = [{"id": 1, "name": "Dark Magician", "card_prices": [{"cardmarket_price": "0.50"}]},
          {"id": 2, "name": "Blue-Eyes White Dragon", "card_prices": [{"cardmarket_price": "6.00"}]}]
    it = [{"id": 2, "name": "Drago Bianco Occhi Blu"}]
    out = build_yugioh(en, it)
    assert out["blue-eyes white dragon"] == 6.0 and out["drago bianco occhi blu"] == 6.0


# --- eBay ---------------------------------------------------------------------------
ITEM = {"itemId": "v1|123|0", "title": "Lotto 1500 carte pokemon con 40 ex 15 full art 5 alt art",
        "price": {"value": "90.00", "currency": "EUR"}, "buyingOptions": ["FIXED_PRICE"],
        "shippingOptions": [{"shippingCostType": "FIXED", "shippingCost": {"value": "5.00", "currency": "EUR"}}],
        "seller": {"username": "mario", "feedbackPercentage": "99.8", "feedbackScore": 1234},
        "itemLocation": {"country": "IT"}, "itemWebUrl": "https://www.ebay.it/itm/123",
        "image": {"imageUrl": "https://i.ebayimg.com/x.jpg"}}


def test_to_listing():
    lst = to_listing(ITEM, "pokemon", "EBAY_IT")
    assert lst.price == 90 and lst.shipping == 5 and lst.seller_feedback == 1234 and not lst.auction
    usd = dict(ITEM, price={"value": "90", "currency": "USD"})
    assert to_listing(usd, "pokemon", "EBAY_IT") is None
    auc = dict(ITEM, buyingOptions=["AUCTION"], currentBidPrice={"value": "12.50", "currency": "EUR"}, bidCount=3)
    a = to_listing(auc, "pokemon", "EBAY_IT")
    assert a.auction and a.price == 12.5 and a.bids == 3


def test_message_format():
    lst = to_listing(ITEM, "pokemon", "EBAY_IT")
    v = evaluate(parse(lst.title, "pokemon"), lst, CFG)
    msg = format_message(lst, v)
    assert "🟢 Occasione Pokémon" in msg and "eBay.it" in msg and "95,00 €" in msg and "228,80 €" in msg
    assert "×2,4" in msg and "Apri su eBay" in msg and "1.500 carte" in msg


# --- giro completo con eBay e Telegram finti ----------------------------------------
class FakeEbay:
    def __init__(self, items=None, error=None):
        self.items, self.error, self.calls = items or [], error, 0

    def search(self, mp, cat, q, auction=False, **kw):
        self.calls += 1
        if self.error:
            raise self.error
        return [] if auction or "pokemon" not in q else list(self.items)


class FakeTG:
    def __init__(self):
        self.sent = []

    def configured(self, game="default"):
        return True

    def send(self, text, game="default", image=None):
        self.sent.append(text)
        return True


def test_run_notifies_once_and_drop(tmp_path):
    st = State(str(tmp_path / "seen.json"))
    bad = dict(ITEM, itemId="v1|2|0", title="Lotto 50 carte pokemon proxy")
    tg = FakeTG()
    stats = m.run(CFG, ebay=FakeEbay([ITEM, bad]), tg=tg, state=st, matchers={}, singles={})
    assert stats["sent"] == 1 and stats["excluded"] == 1 and len(tg.sent) == 1
    # stesso annuncio: niente doppioni (4 siti restituiscono lo stesso id)
    tg2 = FakeTG()
    m.run(CFG, ebay=FakeEbay([ITEM]), tg=tg2, state=State(str(tmp_path / "seen.json")), matchers={}, singles={})
    assert tg2.sent == []
    # ribasso del 20%
    cheaper = dict(ITEM, price={"value": "71.00", "currency": "EUR"})
    tg3 = FakeTG()
    m.run(CFG, ebay=FakeEbay([cheaper]), tg=tg3, state=State(str(tmp_path / "seen.json")), matchers={}, singles={})
    assert len(tg3.sent) == 1 and "Ribasso" in tg3.sent[0] and "Prima costava 95,00 €" in tg3.sent[0]


def test_run_api_error_alert(tmp_path):
    st = State(str(tmp_path / "seen.json"))
    tg = FakeTG()
    stats = m.run(CFG, ebay=FakeEbay(error=EbayError(403, "insufficient permissions")), tg=tg, state=st,
                  matchers={}, singles={})
    assert stats["errors"] > 0 and len(tg.sent) == 1 and "403" in tg.sent[0]
    tg2 = FakeTG()
    m.run(CFG, ebay=FakeEbay(error=EbayError(403, "x")), tg=tg2, state=State(str(tmp_path / "seen.json")),
          matchers={}, singles={})
    assert tg2.sent == []           # al massimo un avviso ogni 6 ore


class SeqEbay(FakeEbay):
    """Solleva gli errori della lista uno dopo l'altro (l'ultimo si ripete)."""
    def __init__(self, errors):
        super().__init__()
        self.errors = list(errors)

    def search(self, mp, cat, q, auction=False, **kw):
        self.calls += 1
        raise self.errors.pop(0) if len(self.errors) > 1 else self.errors[0]


def test_api_alert_after_network_error(tmp_path):
    # primo errore di rete, poi eBay rifiuta per permessi: l'avviso deve partire lo stesso
    st = State(str(tmp_path / "seen.json"))
    tg = FakeTG()
    stats = m.run(CFG, ebay=SeqEbay([EbayError(0, "rete non raggiungibile"), EbayError(403, "denied")]),
                  tg=tg, state=st, matchers={}, singles={})
    assert stats["errors"] > 1 and len(tg.sent) == 1 and "403" in tg.sent[0]
    # solo errori di rete: nessun avviso di permessi
    tg2 = FakeTG()
    m.run(CFG, ebay=SeqEbay([EbayError(0, "rete")]), tg=tg2, state=State(str(tmp_path / "s2.json")),
          matchers={}, singles={})
    assert tg2.sent == []


def test_to_listing_odd_numbers():
    odd = dict(ITEM, bidCount="?", seller={"username": "a", "feedbackScore": "1234", "feedbackPercentage": "99.5"})
    lst = to_listing(odd, "pokemon", "EBAY_IT")
    assert lst.bids == 0 and lst.seller_feedback == 1234
    lst2 = to_listing(dict(ITEM, seller={"username": "a", "feedbackScore": "n/d"}), "pokemon", "EBAY_IT")
    assert lst2.seller_feedback is None


def test_state_keeps_only_fingerprints(tmp_path):
    st = State(str(tmp_path / "seen.json"))
    st.remember("v1|123|0", 95)
    st.save()
    raw = open(tmp_path / "seen.json").read()
    assert "123" not in raw.replace('"c":9500', "") and json.loads(raw)["seen"]


@pytest.mark.parametrize("title,count,vintage", [
    ("Lotto 2000 carte pokemon comuni", 2000, False),
    ("Lot of 2000 cards pokemon", 2000, False),
    ("Lotto carte pokemon set base 1999 150 carte", 150, True),
])
def test_year_vs_count(title, count, vintage):
    p = parse(title, "pokemon")
    assert p.count == count and p.vintage == vintage


def test_named_card_takes_rarity_without_double_count():
    v = ev("Lotto 50 carte pokemon Umbreon VMAX alt art", 80, 5, matcher=POKE)
    descr = [d for d, _ in v.lines]
    assert descr[0].startswith("Umbreon Vmax") and not any(d.startswith(("VMAX", "Alt Art")) for d in descr)
    assert v.value == pytest.approx(96 + 49 * 0.02, abs=0.01)   # 120×0,8 batte i 20 € dell'alt art


def test_dark_magician_is_not_magic_the_gathering():
    assert parse("Lotto 100 carte yugioh Dark Magician Girl", "yugioh").other_game is None
    assert parse("Lotto 100 carte yugioh e magic", "yugioh").other_game


def test_preview_header():
    lst = Listing(title="lotto 10 carte pokemon", price=50, game="pokemon")
    v = evaluate(parse(lst.title, "pokemon"), lst, CFG)
    assert format_message(lst, v, preview=True).startswith("<b>⚪ Anteprima")


# titoli veri visti su eBay che il bot leggeva male
@pytest.mark.parametrize("title,game", [
    ("Pokémon Pikachu carte ITA 2023 Full Art Olografiche 040/078 048/078", "pokemon"),
    ("Pokemon Snorlax 341/414 Start Deck 100 PSA 10 Trading Card", "pokemon"),
    ("Carte Pokemon Lillie's Clefairy ex sv9 126/100 SAR Japonaise", "pokemon"),
    ("Yu-Gi-Oh PSA10 Enlightenment Paladin BOSH-JP047 Ghost Rare 2015 Japanese", "yugioh"),
    ("Meowth 330/414 PSA 10 GEM MINT Start Deck 100 Pokemon Card", "pokemon"),
])
def test_single_cards_are_not_lots(title, game):
    v = ev(title, 30, 0, game=game)
    assert v.excluded == "carta singola, non un lotto"


@pytest.mark.parametrize("title", [
    "Pokémon Koraidon ex 231/198 & 254/198 Full Art Gold Scarlet Violet Bundle",
    "Pokémon Karten Set: Duflor 198, Cynthias Kryppuk 244 & Wailord 162 IR Holo NM",
    "Pokemon Lot Mega Charizard X ex 013/094 & MEP 029, Wigglytuff 105/094 IR + Bulk",
    "Pokemon TCG Mimikyu 075 Shrouded Fable 2024 Holo English 2-Card Lot",
])
def test_collector_numbers_and_years_are_not_quantities(title):
    p = parse(title, "pokemon")
    assert all(q <= 60 for q in p.hits.values()), p.hits
    assert not is_deal(ev(title, 20, 5), CFG)


def test_lot_size_is_not_named_quantity():
    v = ev("Yu-Gi-Oh! Japanese Foil Card Lot 5 Blue-Eyes White Dragon Dark Magician Girl", 20, 5,
           game="yugioh", matcher=YGO)
    assert not any(d.startswith("5×") for d, _ in v.lines)


# --- carte singole e lingue ------------------------------------------------------
from lotti.singles import SinglesIndex  # noqa: E402

POKE_SINGLES = SinglesIndex("pokemon", {
    "charizard ex|199": [[150.0, "en", "151"]],
    "lillie's clefairy ex|126": [[60.0, "ja", "Battle Partners"]],
    "pikachu ex|238": [[40.0, "en", "Surging Sparks"], [25.0, "ja", "Super Electric Breaker"]],
})
YGO_SINGLES = SinglesIndex("yugioh", {"MACR-036": ["Ash Blossom & Joyous Spring", 20.0, "Secret Rare"]})


def single(title, price, ship=0.0, game="pokemon", country="IT", **kw):
    lst = Listing(title=title, price=price, shipping=ship, game=game, country=country, **kw)
    idx = POKE_SINGLES if game == "pokemon" else YGO_SINGLES
    return m.value_listing(parse(title, game), lst, CFG, None, idx), lst


def test_single_pokemon_by_name_and_number():
    (v, deal), lst = single("Charizard ex 199/165 SIR 151 inglese NM", 80, 5)
    assert lst.single and v.value == 135.0 and deal          # 150 × 0,9
    assert "Charizard Ex 199" in v.lines[0][0]


def test_single_japanese_uses_japanese_print():
    (v, _), _ = single("Pikachu ex 238/191 giapponese", 10, 2, country="JP")
    assert v.value == pytest.approx(25 * 0.9)


def test_single_korean_gets_multiplier():
    (v, _), _ = single("Pikachu ex 238/191 korean", 10, 2, country="KR")
    assert v.value == pytest.approx(40 * 0.5 * 0.9)


def test_single_unknown_card_not_valued():
    (v, deal), _ = single("Mewtwo ex 999/165 inglese", 5)
    assert v.excluded and not deal


def test_single_graded_excluded():
    (v, _), _ = single("Charizard ex 199/165 PSA 10", 100)
    assert "gradata" in v.excluded


def test_single_yugioh_by_set_code():
    (v, deal), lst = single("Ash Blossom & Joyous Spring MACR-EN036 Secret Rare", 3, 1, game="yugioh", country="US")
    assert lst.single and v.value == pytest.approx(20 * 0.92 * 0.75 * 0.9, abs=0.01)
    assert v.confidence_label == "media"


@pytest.mark.parametrize("title,country", [
    ("Yu-Gi-Oh! Maestra delle Catene Amazoness RP01-IT097 Italiano", "IT"),
    ("Carte Yu-Gi-Oh Dragon Blanc aux Yeux Bleus YAP1-JP001 Occasion", "JP"),
    ("Yu-Gi-Oh! Axträuber TP1-I002 Italienisch", "IT"),
])
def test_single_yugioh_non_english_prints_not_valued(title, country):
    (v, deal), _ = single(title, 30, 5, game="yugioh", country=country)
    assert v.excluded and not deal


@pytest.mark.parametrize("title,country,excluded", [
    ("Lotto 500 carte pokemon deutsch mit 20 ex", "DE", "lingua tedesco"),
    ("Lot 500 cartes pokemon francaises 20 ex", "FR", "lingua francese"),
    ("Lotto 500 carte pokemon con 20 ex", "DE", "lingua non indicata, probabilmente tedesco"),
    ("Lotto 500 carte pokemon con 20 ex", "ES", "lingua non indicata, probabilmente spagnolo"),
])
def test_language_filter_excludes(title, country, excluded):
    v = ev(title, 10, 0, country=country)
    assert v.excluded and v.excluded.startswith(excluded)


@pytest.mark.parametrize("title,country", [
    ("Lotto 500 carte pokemon con 20 ex", "IT"),
    ("Konvolut 500 Pokemon Karten englisch 20 ex", "DE"),     # tedesco che vende carte inglesi
    ("Lot 500 cartes pokemon japonaises 20 ex", "FR"),
    ("500 pokemon cards lot 20 ex", "US"),
])
def test_language_filter_keeps(title, country):
    assert not ev(title, 10, 0, country=country).excluded


@pytest.mark.parametrize("title", [
    "Dark Dragonair 38/110 Legendary Collection 2002 Pokémon Card WOTC Vintage",
    "Beedrill Rare Base Set 17/102 1999 Pokemon Card WOTC RETIRED",
    "2021 Pokemon Celebrations Birthday Pikachu Classic Collection 24 CGC Pristine 10",
    "PSA 8 Gastly #92 Vending Series III 1998 Pokemon Card Japanese Old Back NM-MT",
])
def test_years_and_graded_singles_are_not_lots(title):
    p = parse(title, "pokemon")
    assert p.count is None and p.single


# --- rete che cade: diventa un errore eBay (si salta la ricerca, non il giro) ---
class _Resp:
    def __init__(self, status=200, data=None, bad_json=False):
        self.status_code, self.ok, self._data, self._bad = status, status < 400, data or {}, bad_json
        self.text = "x"

    def json(self):
        if self._bad:
            raise ValueError("non JSON")
        return self._data


class _Session:
    def __init__(self, get):
        self._get = get

    def post(self, *a, **k):
        return _Resp(200, {"access_token": "t", "expires_in": 7200})

    def get(self, *a, **k):
        r = self._get.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_ebay_network_errors_become_ebay_errors():
    import requests
    from lotti.ebay import Ebay
    eb = Ebay("id", "secret", session=_Session([requests.ConnectionError("giù"), _Resp(200, bad_json=True),
                                                _Resp(200, {"itemSummaries": [{"itemId": "1"}]})]))
    for _ in range(2):
        with pytest.raises(EbayError) as e:
            eb.search("EBAY_IT", "183455", "pokemon")
        assert e.value.status in (0, 200)
    assert eb.search("EBAY_IT", "183455", "pokemon") == [{"itemId": "1"}]


def test_run_survives_network_error(tmp_path):
    from lotti.ebay import Ebay
    import requests
    eb = Ebay("id", "secret", session=_Session([requests.Timeout("lento")] + [_Resp(200, {"itemSummaries": []})] * 99))
    stats = m.run(CFG, ebay=eb, tg=FakeTG(), state=State(str(tmp_path / "seen.json")), matchers={}, singles={},
                  log=lambda *a: None)
    assert stats["errors"] == 1 and eb.calls > 1


def test_telegram_429_does_not_loop_forever(monkeypatch):
    import lotti.notify as nt
    calls = []

    class R:
        status_code, ok, text = 429, False, "too many"

        def json(self):
            return {"parameters": {"retry_after": 1}}

    monkeypatch.setattr(nt.requests, "post", lambda *a, **k: calls.append(1) or R())
    monkeypatch.setattr(nt.time, "sleep", lambda s: None)
    tg = nt.Telegram(token="t", chats={"default": "1", "pokemon": "1"})
    assert tg.send("ciao", game="pokemon") is False
    assert len(calls) == 3


# --- "Platin" (platino in tedesco) non è una "tin", "robuste" non sono "buste" ---
@pytest.mark.parametrize("title,game", [
    ("Yugioh Sammlung 200 Karten Secret Platin Rare Englisch", "yugioh"),
    ("Lotto 50 carte pokemon con custodie robuste", "pokemon"),
])
def test_words_ending_like_sealed_products(title, game):
    assert parse(title, game).sealed is None


@pytest.mark.parametrize("title", ["Pokemon Tin 5 carte", "2 Mega Tins yugioh", "lotto buste pokemon"])
def test_sealed_products_still_excluded(title):
    assert parse(title, "pokemon").sealed


def test_listing_of_other_game_is_valued_by_its_own_search(tmp_path):
    """Un lotto Yu-Gi-Oh! che compare anche cercando "pokemon" va valutato nella ricerca Yu-Gi-Oh!."""
    class E:
        calls = 0

        def search(self, *a, **k):
            return [{"itemId": "x1", "title": "Lotto 100 carte Yu-Gi-Oh inglese", "buyingOptions": ["FIXED_PRICE"],
                     "price": {"value": "5", "currency": "EUR"}, "itemLocation": {"country": "IT"}}]
    games = []

    class Spia(dict):
        def get(self, game, default=None):
            games.append(game)
    st = m.run(CFG, ebay=E(), tg=FakeTG(), state=State(str(tmp_path / "s.json")), matchers=Spia(), singles={},
               log=lambda *a: None)
    assert st["evaluated"] + st["excluded"] == 1 and games == ["yugioh"]


# --- Telegram senza chat per un gioco: l'occasione non risulta inviata ------------
def test_unconfigured_chat_is_not_sent(tmp_path, monkeypatch):
    import lotti.notify as nt
    monkeypatch.setattr(nt.requests, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("niente rete")))
    tg = nt.Telegram(token="t", chats={"pokemon": None, "yugioh": "1", "default": None})
    assert tg.send("ciao", game="pokemon") is False
    assert nt.Telegram(token="t", chats={"pokemon": None}, dry_run=True).send("ciao", game="pokemon") is True
    st = State(str(tmp_path / "seen.json"))
    stats = m.run(CFG, ebay=FakeEbay([ITEM]), tg=tg, state=st, matchers={}, singles={}, log=lambda *a: None)
    assert stats["sent"] == 0
    # al giro dopo, con la chat configurata, l'occasione arriva
    tg2 = FakeTG()
    stats = m.run(CFG, ebay=FakeEbay([ITEM]), tg=tg2, state=State(str(tmp_path / "seen.json")),
                  matchers={}, singles={}, log=lambda *a: None)
    assert stats["sent"] == 1 and len(tg2.sent) == 1


def test_api_alert_uses_a_configured_game_chat(tmp_path):
    class TG(FakeTG):
        def configured(self, game="default"):
            return game == "pokemon"

        def send(self, text, game="default", image=None):
            self.sent.append(game)
            return game == "pokemon"
    tg = TG()
    st = State(str(tmp_path / "seen.json"))
    m.run(CFG, ebay=FakeEbay(error=EbayError(401, "x")), tg=tg, state=st, matchers={}, singles={},
          log=lambda *a: None)
    assert tg.sent == ["pokemon"] and st.data.get("last_api_alert")


# --- token eBay illeggibile: errore eBay normale, il giro continua -----------------
@pytest.mark.parametrize("resp", [_Resp(200, bad_json=True), _Resp(200, {"error": "x"})])
def test_bad_token_response_is_ebay_error(resp):
    from lotti.ebay import Ebay

    class S(_Session):
        def post(self, *a, **k):
            return resp
    eb = Ebay("id", "secret", session=S([]))
    with pytest.raises(EbayError):
        eb.search("EBAY_IT", "1", "pokemon")


def test_search_response_not_an_object_is_ebay_error():
    from lotti.ebay import Ebay
    eb = Ebay("id", "secret", session=_Session([_Resp(200, ["lista"])]))
    with pytest.raises(EbayError):
        eb.search("EBAY_IT", "1", "pokemon")


# --- "fra" è italiano, "120 HP" sono i punti vita ---------------------------------
def test_fra_is_not_french():
    assert "french" not in parse("Lotto 100 carte Pokemon fra cui holo e rare", "pokemon").languages
    assert "french" in parse("Lot 100 cartes pokemon francais", "pokemon").languages


@pytest.mark.parametrize("title,damaged", [
    ("Charizard 120 HP 4/102 Set Base", False),
    ("Charizard HP 120 Set Base", False),
    ("Charizard 120HP holo", False),
    ("Lotto 50 carte pokemon HP", True),
    ("Lot 100 cards pokemon condition HP/MP", True),
])
def test_hp_points_are_not_damage(title, damaged):
    assert parse(title, "pokemon").damaged is damaged


@pytest.mark.parametrize("title,damaged", [
    ("Lotto 100 carte Pokemon non rovinate", False),
    ("Lotto 100 carte Pokemon rovinate", True),
    ("Pokemon Karten Sammlung unbespielt", False),
    ("Pokemon cards lot never played", False),
    ("Pokemon cards lot played", True),
    ("Lot cartes Pokemon non abimees", False),
    ("Lotto carte Pokemon mai giocate", False),
])
def test_negated_damage(title, damaged):
    assert parse(title, "pokemon").damaged is damaged
