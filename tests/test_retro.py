"""Yu-Gi-Oh! retro (lista di ping-carte) e priorità ai Pokémon."""
import os
import sys
from datetime import date

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lotti import main as m  # noqa: E402
from lotti.parser import parse  # noqa: E402
from lotti.retro import Retro, build  # noqa: E402
from lotti.singles import SinglesIndex  # noqa: E402
from lotti.state import State  # noqa: E402
from lotti.valuation import Listing  # noqa: E402

CFG = m.load_config(os.path.join(ROOT, "config.yaml"))
CONFIG = {"cards": ["Necro Gardna", "Fire Hand", "Honest", "Sangan"], "old_expansion_codes": ["taev", "jump"]}
INDEX = {"expansions": {
    "1": {"name": "Tactical Evolution", "code": "taev", "release": "2007-08-04", "blueprints": {
        "10": {"name": "Necro Gardna", "number": "012", "rarity": "Super Rare"},
        "11": {"name": "Necro Gardna", "number": "012ul", "rarity": "Ultimate Rare"},
        "12": {"name": "Altra Carta", "number": "013", "rarity": "Rare"}}},
    "2": {"name": "Duel Power", "code": "dupo", "release": "2019-04-03", "blueprints": {
        "20": {"name": "Necro Gardna", "number": "050", "rarity": "Ultra Rare"}}}}}
DAY = "2026-12-20"
HISTORY = {"10:1st": {DAY: 3000, "2026-01-01": 1}, "10:unl": {DAY: 2000}, "11:unl": {DAY: 9000}, "12": {DAY: 500},
           "20": {DAY: 700}}
DATA = build(CONFIG, INDEX, HISTORY, "2014-07-31", today=date(2026, 12, 24))
RETRO = Retro(DATA)


def value(title, price=5, **kw):
    lst = Listing(title=title, price=price, shipping=1, game="yugioh", country="US", **kw)
    v, deal = m.value_listing(parse(title, "yugioh"), lst, CFG, None, SinglesIndex("yugioh", {}, RETRO))
    return v, deal, lst


def test_build_keeps_only_listed_retro_prints():
    assert set(DATA["prints"]) == {"TAEV-012"} and "dupo" not in DATA["codes"]


@pytest.mark.parametrize("title,ref", [
    ("Yugioh Necro Gardna TAEV-EN012 Super Rare 1st Edition", 30),
    ("Yugioh Necro Gardna TAEV-EN012 Super Rare Unlimited", 20),
    ("Yugioh Necro Gardna TAEV-EN012 Ultimate Rare", 90),
    ("Yugioh Necro Gardna TAEV-EN012", 20),                      # senza rarità: la più economica
])
def test_single_price_by_print(title, ref):
    v, _, lst = value(title)
    assert v.value == pytest.approx(ref * 0.85 * 0.9, abs=0.01) and lst.listed == ["Necro Gardna"]


@pytest.mark.parametrize("title", [
    "Yugioh Necro Gardna DUPO-EN050 Ultra Rare",                 # in lista, ma ristampa moderna
    "Yugioh Altra Carta TAEV-EN013 Rare",                        # retro, ma non in lista
])
def test_other_singles_excluded(title):
    v, deal, _ = value(title)
    assert v.excluded.startswith("Yu-Gi-Oh!: non è una stampa retro") and not deal


@pytest.mark.parametrize("title,kept", [
    ("Yugioh lot 50 cards Necro Gardna Sangan", True),
    ("Yugioh lot 100 cards Tactical Evolution", True),
    ("Yugioh lot 100 cards TAEV commons", True),
    ("Yugioh Edison format 100 card lot", True),
    ("Yugioh 2008 lot 100 cards", True),
    ("Yugioh lot 100 cards honest seller", False),
    ("Yugioh lot 100 cards Duel Power 2019", False),
    ("Yugioh lot 2010 cards", False),                            # 2010 carte, non l'anno
])
def test_lots(title, kept):
    v, _, _ = value(title)
    assert (v.excluded is None) == kept, v.excluded


def test_pokemon_not_filtered():
    lst = Listing(title="Lot 100 pokemon cards", price=1, game="pokemon", country="US")
    v, _ = m.value_listing(parse(lst.title, "pokemon"), lst, CFG, None, SinglesIndex("pokemon", {}))
    assert not v.excluded


class TG:
    def __init__(self):
        self.sent = []

    def configured(self, game="default"):
        return True

    def send(self, text, game="default", image=None):
        self.sent.append(game)
        return True


def item(i, title, price):
    return {"itemId": i, "title": title, "price": {"value": price, "currency": "USD"}, "buyingOptions": ["FIXED_PRICE"],
            "shippingOptions": [{"shippingCost": {"value": "0", "currency": "USD"}}], "itemLocation": {"country": "US"}}


def test_pages_and_pokemon_first(tmp_path):
    offsets = []

    class Ebay:
        calls = 0

        def search(self, mp, cat, q, auction=False, item_country=None, offset=0, limit=200, **kw):
            self.calls += 1
            offsets.append((q.split()[0], offset))
            if auction or item_country != "US" or cat != "183455":
                return []
            if q == "pokemon":
                return [item(f"p{offset}-{n}", "Lot 1500 pokemon cards english 40 ex 15 full art 5 alt art", "20")
                        if n == 0 else item(f"x{offset}-{n}", "pokemon", "1") for n in range(limit)]
            return [item("y", "Yugioh vintage lot 100 cards english 20 ghost rare", "20")]

    tg = TG()
    m.run(CFG, ebay=Ebay(), tg=tg, state=State(str(tmp_path / "s.json")), matchers={},
          singles={"yugioh": SinglesIndex("yugioh", {}, RETRO)}, rates={"USD": 1, "JPY": 0.006}, log=lambda *a: None)
    assert {o for g, o in offsets if g == "pokemon"} == {0, 200, 400}
    assert {o for g, o in offsets if g == "yugioh"} == {0}
    assert tg.sent == ["pokemon"] * 3 + ["yugioh"]               # anche se il lotto Yu-Gi-Oh! rende di più


@pytest.mark.parametrize("text,factor", [("NM", 1), ("(MP)", 0.7), ("Lightly Played", 0.85), ("HP", 0.55),
                                         ("Damaged", 0.4), ("", 1)])
def test_condition_in_title(text, factor):
    v, _, _ = value(f"Yugioh Necro Gardna TAEV-EN012 Super Rare Unlimited {text}")
    assert v.value == pytest.approx(20 * 0.85 * 0.9 * factor, abs=0.01)
    assert ("condizione non indicata" in v.notes) == (text == "")


@pytest.mark.parametrize("text,factor", [("NM Never Played", 1), ("Not Damaged", 1), ("not played much", 0.7)])
def test_condition_negated(text, factor):
    v, _, _ = value(f"Yugioh Necro Gardna TAEV-EN012 Super Rare Unlimited {text}")
    assert v.value == pytest.approx(20 * 0.85 * 0.9 * factor, abs=0.01)
