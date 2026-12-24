"""Lotti: solo in Italia spediti in Italia, oppure negli USA spediti negli USA."""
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
        return [] if auction or q != "pokemon" else self.answers.get((mp, cat, item_country), [])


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


def test_lot_searches_are_only_italy_and_usa(tmp_path):
    eb, _, _ = go(tmp_path, {})
    assert {a for a in eb.asked if a[1] == LOTS} == {("EBAY_IT", LOTS, "IT", "IT"), ("EBAY_US", LOTS, "US", "US")}
    assert {a[0] for a in eb.asked if a[1] == SINGLES} == {"EBAY_IT", "EBAY_DE", "EBAY_FR", "EBAY_ES", "EBAY_US"}


def test_italian_lot(tmp_path):
    _, tg, _ = go(tmp_path, {("EBAY_IT", LOTS, "IT"): [item("1", "IT")]})
    assert len(tg.sent) == 1 and "45,00 €" in tg.sent[0] and "import" not in tg.sent[0] and "📦" not in tg.sent[0]


def test_american_lot_includes_forwarding_and_import(tmp_path):
    _, tg, _ = go(tmp_path, {("EBAY_US", LOTS, "US"): [item("1", "US", "USD")]})
    # 36 + 4,50 + inoltro 20 + 15 × 2 = 50 + 5 di diritti = 95,50, + IVA 22% = 116,51
    assert len(tg.sent) == 1 and "116,51 €" in tg.sent[0] and "inoltro ≈ 50,00 €" in tg.sent[0]
    assert "📦 Spedizione a un indirizzo in US, poi inoltro in Italia" in tg.sent[0]


@pytest.mark.parametrize("country,sent", [("IT", 1), ("DE", 0), ("US", 0), ("GB", 0)])
def test_lot_listed_among_singles(tmp_path, country, sent):
    _, tg, _ = go(tmp_path, {("EBAY_IT", SINGLES, None): [item("1", country)]})
    assert len(tg.sent) == sent


def test_american_single_among_lots_is_skipped(tmp_path):
    single = item("1", "US", "USD", title="Charizard ex 199/165 english pokemon card")
    _, _, stats = go(tmp_path, {("EBAY_US", LOTS, "US"): [single]})
    assert stats["evaluated"] == 0 and stats["excluded"] == 1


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
    m.market_search(eb, CFG["marketplaces"][0], LOTS, "pokemon", {})
    assert seen["headers"]["X-EBAY-C-ENDUSERCTX"] == "contextualLocation=country%3DIT%2Czip%3D00100"


def test_american_lot_with_unknown_shipping_is_estimated_by_size():
    from lotti.parser import parse
    from lotti.valuation import Listing, evaluate
    lst = Listing(title="Lot 1000 pokemon cards english", price=40, shipping=None, country="US", ship_to="US")
    v = evaluate(parse(lst.title, "pokemon"), lst, CFG)
    # 40 + 15 + inoltro 40 + 5 di diritti = 100, + IVA 22%
    assert v.cost == pytest.approx(122) and "spedizione non indicata" in v.notes
