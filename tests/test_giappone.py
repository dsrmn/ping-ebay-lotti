import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lotti import main as m  # noqa: E402
from lotti.ebay import Ebay, to_listing  # noqa: E402
from lotti.notify import format_message  # noqa: E402
from lotti.parser import parse  # noqa: E402
from lotti.refdata import prices  # noqa: E402
from lotti.singles import SinglesIndex  # noqa: E402
from lotti.state import State  # noqa: E402
from lotti.valuation import Listing, evaluate, total_cost  # noqa: E402

CFG = m.load_config(os.path.join(ROOT, "config.yaml"))
JP = next(mp for mp in CFG["marketplaces"] if mp.get("item_country") == "JP")
ITEM = {"itemId": "v1|9|0", "title": "Pikachu ex 238/193 SAR Pokemon Card Japanese",
        "price": {"value": "50.00", "currency": "USD"}, "buyingOptions": ["FIXED_PRICE"],
        "shippingOptions": [{"shippingCostType": "FIXED", "shippingCost": {"value": "10.00", "currency": "USD"}}],
        "seller": {"username": "tokyo", "feedbackPercentage": "100", "feedbackScore": 500},
        "itemLocation": {"country": "JP"}, "itemWebUrl": "https://www.ebay.com/itm/9"}
INDEX = {"pokemon": SinglesIndex("pokemon", {"pikachu ex|238": [[200.0, "ja", "Super Electric Breaker"]]})}


def cost(price, ship, country="JP"):
    lst = Listing(title="x", price=price, shipping=ship, country=country)
    return total_cost(lst, CFG), lst


def test_import_costs_low_value():
    c, lst = cost(60, 10)                       # (60 + 10 + 5) × 1,22
    assert c == pytest.approx(91.5) and lst.import_costs == pytest.approx(21.5)


def test_import_costs_over_150():
    c, _ = cost(200, 20)                        # diritti: 2 + 220 × 3% + 15 = 23,60
    assert c == pytest.approx((200 + 20 + 23.6) * 1.22, abs=0.01)


def test_import_unknown_shipping_uses_default():
    c, lst = cost(60, None)
    assert c == pytest.approx((60 + 15 + 5) * 1.22) and lst.shipping_estimated and lst.shipping is None


@pytest.mark.parametrize("country", ["IT", "DE", "US", ""])
def test_other_countries_unchanged(country):
    assert cost(60, 10, country)[0] == 70 and cost(60, None, country)[0] == 60


def test_listing_converted_to_euro():
    lst = to_listing(ITEM, "pokemon", "EBAY_US", {"USD": 0.9})
    assert lst.price == 45 and lst.shipping == 9
    assert to_listing(ITEM, "pokemon", "EBAY_US") is None


def test_search_filters():
    seen = {}

    class R:
        ok = True

        def json(self):
            return {}

    class S:
        def get(self, url, params, headers, timeout):
            seen.update(params=params, headers=headers)
            return R()

    eb = Ebay("a", "b", session=S())
    eb._token, eb._token_exp = "t", 9e12
    m.market_search(eb, JP, "183454", "pokemon", {"USD": 0.8}, max_price=400, min_price=10)
    f = seen["params"]["filter"]
    assert "price:[12.5..500.0],priceCurrency:USD" in f
    assert "itemLocationCountry:JP" in f and "deliveryCountry:IT" in f
    assert seen["headers"]["X-EBAY-C-MARKETPLACE-ID"] == "EBAY_US"
    m.market_search(eb, {"id": "EBAY_IT"}, "183454", "pokemon", {}, max_price=400)
    f = seen["params"]["filter"]
    assert "priceCurrency:EUR" in f and "itemLocationCountry" not in f and "deliveryCountry" not in f


class FakeEbay:
    def __init__(self, local=()):
        self.calls, self.markets, self.local = 0, [], list(local)

    def search(self, mp, cat, q, auction=False, item_country=None, ship_to="IT", **kw):
        self.calls += 1
        self.markets.append((mp, item_country))
        return [ITEM] + (self.local if ship_to == "JP" else []) if item_country == "JP" and not auction and q == "pokemon" else []


class FakeTG:
    def __init__(self):
        self.sent = []

    def send(self, text, game="default", image=None):
        self.sent.append(text)
        return True


def test_full_run(tmp_path):
    eb, tg = FakeEbay(), FakeTG()
    m.run(CFG, ebay=eb, tg=tg, state=State(str(tmp_path / "s.json")), matchers={}, singles=INDEX, rates={"USD": 0.9})
    assert eb.calls == 48 and eb.markets.count(("EBAY_US", "JP")) == 16     # nessuna ricerca tagliata dal limite
    assert len(tg.sent) == 1
    # 45 + 9 + 5 di diritti = 59, + IVA 22% = 71,98
    assert "eBay.com" in tg.sent[0] and "import ≈ 17,98 €" in tg.sent[0] and "71,98 €" in tg.sent[0]


def test_run_without_rate_skips_market(tmp_path):
    eb = FakeEbay()
    m.run(CFG, ebay=eb, tg=FakeTG(), state=State(str(tmp_path / "s.json")), matchers={}, singles={}, rates={})
    assert eb.calls == 32 and ("EBAY_US", "JP") not in eb.markets


def test_message_estimated_shipping():
    lst = to_listing(dict(ITEM, shippingOptions=[]), "pokemon", "EBAY_US", {"USD": 0.9})
    v, _ = m.value_listing(parse(lst.title, "pokemon"), lst, CFG, None, INDEX["pokemon"])
    assert "sped. non indicata (stimo 15,00 €) + import" in format_message(lst, v)


# --- cambio ------------------------------------------------------------------------
XML = "<Cube time='2026-12-21'><Cube currency='USD' rate='1.25'/><Cube currency='JPY' rate='160'/></Cube>"


class Net:
    def __init__(self, text=None):
        self.text, self.n = text, 0

    def get(self, *a, **k):
        self.n += 1
        if self.text is None:
            raise OSError("rete giù")
        return self

    def raise_for_status(self):
        pass


def test_fx(tmp_path, monkeypatch):
    monkeypatch.setattr(prices, "CACHE_DIR", str(tmp_path))
    assert prices.get_fx(["USD"], {"USD": 0.92}, 0, Net())["USD"] == 0.92           # rete giù, niente cache
    assert prices.get_fx(["USD"], {"USD": 0.92}, 3, Net(XML))["USD"] == pytest.approx(0.8 * 1.03)
    net = Net()
    assert prices.get_fx(["USD"], {"USD": 0.92}, 0, net)["USD"] == 0.8 and net.n == 0   # dalla cache


def test_japanese_card_never_uses_english_print():
    idx = SinglesIndex("pokemon", {"charizard ex|199": [[150.0, "en", "151"]]})
    lst = Listing(title="Charizard ex 199/165 Japanese Pokemon Card", price=20, shipping=5, country="JP")
    v, deal = m.value_listing(parse(lst.title, "pokemon"), lst, CFG, None, idx)
    assert v.excluded and not deal


# --- spediti solo in Giappone ------------------------------------------------------
def test_forwarding_cost():
    lst = Listing(title="x", price=60, shipping=5, country="JP", domestic_only=True)
    assert total_cost(lst, CFG, 1) == pytest.approx((60 + 5 + 20.02 + 5) * 1.22, abs=0.01)
    lot = Listing(title="Lot 1000 pokemon cards japanese", price=60, shipping=5, country="JP", domestic_only=True)
    evaluate(parse(lot.title, "pokemon"), lot, CFG)
    assert lot.forwarding == 40                       # 20 + 10 × 2


def test_domestic_only_run(tmp_path):
    local = dict(ITEM, itemId="v1|10|0")
    tg = FakeTG()
    stats = m.run(CFG, ebay=FakeEbay([local]), tg=tg, state=State(str(tmp_path / "s.json")), matchers={},
                  singles=INDEX, rates={"USD": 0.9})
    assert stats["domestic_only"] == 1 and len(tg.sent) == 2
    assert [("📦 Non spedisce in Italia" in t) for t in tg.sent] == [False, True]
    assert "inoltro ≈ 20,02 €" in tg.sent[1]


def test_domestic_only_window():
    def it(i, d):
        return {"itemId": i, "itemCreationDate": d, "itemEndDate": d}
    italy, local = [it("a", "2026-12-21"), it("b", "2026-12-20")], [it("a", "2026-12-21"), it("c", "2026-12-20T12"), it("d", "2026-12-01")]
    assert [x["itemId"] for x in m.domestic_only(italy, local, 200, False)] == ["c", "d"]
    assert [x["itemId"] for x in m.domestic_only(italy, local, 2, False)] == ["c"]      # "d" è troppo vecchio: non si sa


def test_domestic_search_context():
    seen = {}

    class R:
        ok = True

        def json(self):
            return {}

    class S:
        def get(self, url, params, headers, timeout):
            seen.update(params=params, headers=headers)
            return R()

    eb = Ebay("a", "b", postal_code="00100", session=S())
    eb._token, eb._token_exp = "t", 9e12
    m.market_search(eb, JP, "183454", "pokemon", {"USD": 0.8}, ship_to="JP")
    assert "deliveryCountry:JP" in seen["params"]["filter"]
    assert seen["headers"]["X-EBAY-C-ENDUSERCTX"] == "contextualLocation=country=JP"
