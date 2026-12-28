"""Si cerca solo negli USA (spediti negli USA) e in Giappone (spediti in Giappone)."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lotti import main as m  # noqa: E402
from lotti.state import State  # noqa: E402

CFG = m.load_config(os.path.join(ROOT, "config.yaml"))
LOTS, SINGLES = "183455", "183454"


def item(i, country, cur="EUR", title="Lot 1500 pokemon cards english 40 ex 15 full art 5 alt art", price="40.00"):
    return {"itemId": i, "title": title, "price": {"value": price, "currency": cur},
            "buyingOptions": ["FIXED_PRICE"],
            "shippingOptions": [{"shippingCost": {"value": "5.00", "currency": cur}}],
            "seller": {"username": "a", "feedbackPercentage": "100", "feedbackScore": 500},
            "itemLocation": {"country": country}, "itemWebUrl": "https://www.ebay.com/itm/1"}


class Ebay:
    def __init__(self, answers):
        self.answers, self.calls, self.asked = answers, 0, []

    def search(self, mp, cat, q, auction=False, item_country=None, ship_to="IT", **kw):
        self.calls += 1
        self.asked.append((mp, cat, item_country, ship_to))
        return [] if auction or not q.startswith("pokemon") else self.answers.get((mp, cat, item_country), [])


class TG:
    def __init__(self):
        self.sent = []

    def configured(self, game="default"):
        return True

    def send(self, text, game="default", image=None):
        self.sent.append(text)
        return True


def go(tmp_path, answers):
    eb, tg = Ebay(answers), TG()
    stats = m.run(CFG, ebay=eb, tg=tg, state=State(str(tmp_path / "s.json")), matchers={}, singles={},
                  rates={"USD": 0.9}, log=lambda *a: None)
    return eb, tg, stats


def test_searches_only_usa_and_japan(tmp_path):
    eb, _, _ = go(tmp_path, {})
    assert set(eb.asked) == {("EBAY_US", c, p, p) for c in (LOTS, SINGLES) for p in ("US", "JP")}
    assert eb.calls == 24 < CFG["search"]["max_api_calls_per_run"]


def test_american_lot_includes_forwarding_and_import(tmp_path):
    _, tg, _ = go(tmp_path, {("EBAY_US", LOTS, "US"): [item("1", "US", "USD")]})
    # 36 + 4,50 + inoltro 20 + 15 × 2 = 50 + 5 di diritti = 95,50, + IVA 22% = 116,51
    assert len(tg.sent) == 1 and "116,51 €" in tg.sent[0] and "inoltro ≈ 50,00 €" in tg.sent[0]
    assert "📦 Spedizione a un indirizzo in US, poi inoltro in Italia" in tg.sent[0]


def test_japanese_lot_listed_among_singles(tmp_path):
    lot = item("1", "JP", "USD", title="Lot 1500 pokemon cards japanese 40 ex 15 full art 5 alt art", price="10.00")
    _, tg, _ = go(tmp_path, {("EBAY_US", SINGLES, "JP"): [lot]})
    assert len(tg.sent) == 1 and "indirizzo in JP" in tg.sent[0]


def only(country, kind):
    mps = [dict(mp, only=kind, ship_to=country) for mp in CFG["marketplaces"][:1]]
    return mps[0], m.lot_countries(dict(CFG, marketplaces=mps))


def test_only_option_keeps_kinds_apart():
    from lotti.valuation import Listing
    us = Listing(title="x", price=1, country="US", ship_to="US")
    mp, frm = only("US", "lots")
    assert m.wrong_place(mp, us, True, frm) and not m.wrong_place(mp, us, False, frm)
    mp, frm = only("US", "singles")
    assert m.wrong_place(mp, us, False, frm) and not m.wrong_place(mp, us, True, frm)


def test_delivery_context():
    from lotti.ebay import Ebay as RealEbay
    seen = {}

    class R:
        ok = True

        def json(self):
            return {}

    class S:
        def get(self, url, params, headers, timeout):
            seen.update(params=params, headers=headers)
            return R()

    eb = RealEbay("a", "b", postal_code="00100", session=S())
    eb._token, eb._token_exp = "t", 9e12
    us = next(mp for mp in CFG["marketplaces"] if mp.get("ship_to") == "US")
    m.market_search(eb, us, LOTS, "pokemon", {"USD": 0.9})
    assert seen["headers"]["X-EBAY-C-ENDUSERCTX"] == "contextualLocation=country%3DUS"
    assert "itemLocationCountry:US,deliveryCountry:US" in seen["params"]["filter"]
    m.market_search(eb, {"id": "EBAY_IT"}, LOTS, "pokemon", {})
    assert seen["headers"]["X-EBAY-C-ENDUSERCTX"] == "contextualLocation=country%3DIT%2Czip%3D00100"


def test_american_lot_with_unknown_shipping_is_estimated_by_size():
    from lotti.parser import parse
    from lotti.valuation import Listing, evaluate
    lst = Listing(title="Lot 1000 pokemon cards english", price=40, shipping=None, country="US", ship_to="US")
    v = evaluate(parse(lst.title, "pokemon"), lst, CFG)
    # 40 + 15 + inoltro 40 + 5 di diritti = 100, + IVA 22%
    assert v.cost == pytest.approx(122) and "spedizione non indicata" in v.notes


def test_japanese_prices_in_yen(tmp_path):
    lot = item("1", "JP", "JPY", title="Lot 1500 pokemon cards japanese 40 ex 15 full art 5 alt art", price="2000")
    lot["shippingOptions"][0]["shippingCost"]["value"] = "500"
    tg, lines = TG(), []
    kw = dict(matchers={}, singles={}, log=lines.append)
    eb = {("EBAY_US", LOTS, "JP"): [lot]}
    m.run(CFG, ebay=Ebay(eb), tg=tg, state=State(str(tmp_path / "a.json")), rates={"USD": 0.9, "JPY": 0.006}, **kw)
    assert len(tg.sent) == 1 and "💶 12,00 € + sped. 3,00 €" in tg.sent[0]
    assert not any("prezzo leggibile" in x for x in lines)
    m.run(CFG, ebay=Ebay(eb), tg=TG(), state=State(str(tmp_path / "b.json")), rates={"USD": 0.9}, **kw)
    assert any("1 annunci senza prezzo leggibile" in x for x in lines)


def test_rates_include_yen(monkeypatch):
    from lotti.refdata import prices
    monkeypatch.setattr(prices, "get_fx", lambda cur, fb, mg: list(cur))
    assert m.load_rates(CFG) == ["JPY", "USD"]


def test_one_broken_listing_does_not_stop_the_run(tmp_path, monkeypatch):
    """Un annuncio che manda in errore la valutazione viene saltato: gli altri sono valutati
    e notificati come sempre."""
    real = m.value_listing

    def flaky(p, lst, *a, **kw):
        if lst.item_id == "rotto":
            raise ZeroDivisionError("dato strano")
        return real(p, lst, *a, **kw)
    monkeypatch.setattr(m, "value_listing", flaky)
    good = [item(f"ok{i}", "US", "USD", price="40.00") for i in range(3)]
    eb, tg, stats = go(tmp_path, {("EBAY_US", LOTS, "US"): [item("rotto", "US", "USD")] + good})
    assert stats["item_errors"] == 1 and stats["listings"] == 4 and stats["evaluated"] + stats["excluded"] == 3


def test_title_missing_is_not_an_error(tmp_path):
    it = item("senza-titolo", "US", "USD")
    it["title"] = None
    eb, tg, stats = go(tmp_path, {("EBAY_US", LOTS, "US"): [it]})
    assert stats["item_errors"] == 0


def test_all_listings_broken_makes_the_run_fail(tmp_path, monkeypatch):
    """Se quasi tutti gli annunci danno errore è un difetto del programma: il giro diventa rosso."""
    def broken(*a, **kw):
        raise ValueError("difetto")
    monkeypatch.setattr(m, "value_listing", broken)
    with pytest.raises(RuntimeError, match="errori inattesi"):
        go(tmp_path, {("EBAY_US", LOTS, "US"): [item(f"x{i}", "US", "USD") for i in range(3)]})
