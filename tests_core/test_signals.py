"""Bonus track B, step 1: reading the outside world and checking the model's judgement (no model calls)."""

from app import config, dataset
from app.signals import assess, sources

SETTINGS = config.load()
DATA = dataset.load(str(SETTINGS.db_path))
CUSTOMERS = sources.load_retailers(SETTINGS.db_path)
NEWS = {news.id: news for news in sources.load_news()}
COCONUT = NEWS["2027-01-05_thai_coconut_harvest"]


class _FakeLlm:
    def __init__(self, readings: list[assess.Reading]):
        self.readings = list(readings)
        self.inputs: list[str] = []

    def structured(self, name, instructions, user_input, output):  # pylint: disable=unused-argument
        self.inputs.append(user_input)
        return self.readings.pop(0)


def _reading(**changes) -> assess.Reading:
    values = {
        "relevance": "affects_plan",
        "reason": "Lotavana rations coconut products.",
        "products": ["Coconut Chips 100 g", "Coconut Water 500 ml", "Coconut Milk 400 ml"],
        "suppliers": ["Lotavana Foods"],
        "alternatives": ["Castorella Alimentos"],
        "effects": ["less_quantity", "higher_price"],
        "from_date": "2027-01-01",
        "to_date": "2027-03-31",
        "quote": "Buyers in Europe should expect quantity limits and, in some cases, higher prices from February.",
    }
    return assess.Reading.model_validate({**values, **changes})


# Sources ---------------------------------------------------------------------------------------


def test_news_and_replies_are_read() -> None:
    assert len(NEWS) == 6
    assert COCONUT.title == "Drought cuts Thai coconut harvest by a third"
    assert COCONUT.source == "Asia Agri Wire, 5 January 2027"
    replies = sources.load_replies(DATA["suppliers"])
    assert sorted(reply.supplier_id for reply in replies) == [1, 2, 3, 4, 5, 6]
    assert all(reply.subject.startswith("RE:") and reply.text for reply in replies)


def test_retailers_come_from_the_database() -> None:
    assert [customer["name"] for customer in CUSTOMERS] == ["Nordkorba", "Frischwella", "Drogarina", "Vendimora", "Koopelio"]


# What code finds -------------------------------------------------------------------------------


def test_product_names_are_found_without_pack_size() -> None:
    assert assess.product_phrase("Coconut Water 500 ml") == "Coconut Water"
    assert assess.product_phrase("Cleaning Sponges 5-pack") == "Cleaning Sponges"
    found = assess.match(COCONUT.full_text(), DATA, CUSTOMERS)
    assert [mention.id for mention in found.products] == [1, 7, 14]


def test_a_country_points_to_our_suppliers_there() -> None:
    found = assess.match(COCONUT.full_text(), DATA, CUSTOMERS)
    from_thailand = {mention.name for mention in found.countries if mention.id is not None}
    assert from_thailand == {"Lotavana Foods", "Siamelle Naturals"}  # Siamelle's "TH" counts as Thailand
    assert {mention.name for mention in found.countries if mention.id is None} == {"Philippines", "Vietnam"}


def test_customer_and_warehouse_names_are_found() -> None:
    found = assess.match(NEWS["2027-01-08_vendimora_app"].full_text(), DATA, CUSTOMERS)
    assert found.customers == ["Vendimora"] and found.warehouses == ["Munich"] and not found.products


def test_nothing_is_found_in_unrelated_news() -> None:
    assert assess.match(NEWS["2027-01-04_cocoa_record"].full_text(), DATA, CUSTOMERS).empty()


# Code checks the model -------------------------------------------------------------------------


def test_a_clean_reading_is_kept() -> None:
    found = assess.check(COCONUT, _reading(), assess.Matches(), DATA)
    assert found.relevance == "affects_plan" and found.quote_found and not found.notes
    assert [m.id for m in found.suppliers] == [1] and [m.id for m in found.alternatives] == [6]
    assert "Brenkhof Produktion -> Coconut Milk 400 ml" in found.lanes


def test_unknown_names_are_dropped_and_reported() -> None:
    found = assess.check(COCONUT, _reading(products=["Coconut Oil 1 l", "Coconut Water"]), assess.Matches(), DATA)
    assert [m.name for m in found.products] == ["Coconut Water 500 ml"]
    assert any("Coconut Oil 1 l" in note for note in found.notes)


def test_no_product_and_no_supplier_cannot_affect_the_plan() -> None:
    found = assess.check(COCONUT, _reading(products=[], suppliers=[], alternatives=[]), assess.Matches(), DATA)
    assert found.relevance == "watch" and found.model_relevance == "affects_plan"


def test_an_effect_after_the_last_order_week_is_only_watched() -> None:
    # The plan ends on Sunday 4 April, but its last orders are placed in the week of Monday 29 March.
    found = assess.check(COCONUT, _reading(from_date="2027-04-01", to_date=None), assess.Matches(), DATA)
    assert found.relevance == "watch" and "29 Mar 2027" in found.notes[0]
    kept = assess.check(COCONUT, _reading(from_date="2027-03-29", to_date=None), assess.Matches(), DATA)
    assert kept.relevance == "affects_plan"


def test_an_effect_that_ended_before_the_plan_is_only_watched() -> None:
    found = assess.check(COCONUT, _reading(from_date="2026-10-01", to_date="2026-12-31"), assess.Matches(), DATA)
    assert found.relevance == "watch"


def test_a_quote_that_is_not_in_the_text_is_flagged() -> None:
    found = assess.check(COCONUT, _reading(quote="Coconut prices double overnight."), assess.Matches(), DATA)
    assert not found.quote_found and any("word for word" in note for note in found.notes)


def test_a_supplier_is_never_hit_and_helping_at_once() -> None:
    found = assess.check(COCONUT, _reading(alternatives=["Lotavana Foods", "Castorella Alimentos"]), assess.Matches(), DATA)
    assert [m.id for m in found.alternatives] == [6]


def test_the_assessor_sends_catalog_candidates_and_news() -> None:
    fake = _FakeLlm([_reading(), _reading(relevance="not_relevant", products=[], suppliers=[], alternatives=[])])
    assessor = assess.Assessor(fake, DATA, CUSTOMERS)
    results = assessor.assess_all([NEWS["2027-01-04_cocoa_record"], COCONUT])
    assert [found.relevance for found in results] == ["affects_plan", "not_relevant"]
    assert "<candidates_found_by_code>" in fake.inputs[0] and "Vendimora (Munich)" in fake.inputs[0]
    assert "Drought cuts Thai coconut harvest" in fake.inputs[1]
