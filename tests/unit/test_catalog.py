from datetime import date

import pytest

from src.catalog.ingest import IngestError, parse_row
from src.catalog.models import format_cents
from src.catalog.store import SearchFilters, get_catalog, quarter_end

CATALOG = get_catalog()

# Rows from the project specification, checked against the ingested booklet.
SPEC_ROWS = [
    ("2003", "10 mg", "45 ct", 925, False),
    ("1970", "20 mg", "42 ct", 2500, True),
    ("1166", "4 mg / 30 mg", "16 ct", 700, False),
    ("2200", "2 mg", "12 ct", 1125, True),
    ("2429", "", "30 ct", 3250, False),
    ("1253", "", "1 ct", 4025, False),
    ("1738", "", "1 ct", 1700, False),
]


@pytest.mark.parametrize(("number", "strength", "packaging", "cents", "flag"), SPEC_ROWS)
def test_rows_match_the_booklet(number, strength, packaging, cents, flag):
    p = CATALOG.get(number)
    assert (p.strength, p.packaging, p.price_cents, p.part_b_d) == (
        strength,
        packaging,
        cents,
        flag,
    )


def test_catalog_is_complete():
    assert len(CATALOG.products) == 628
    assert len(CATALOG.categories) == 28
    assert sum(p.part_b_d for p in CATALOG.products) == 17
    assert not [p for p in CATALOG.products if p.strength.startswith("mg")]


def _word(text, x0, top=100.0, width=20.0):
    return {"text": text, "x0": x0, "x1": x0 + width, "top": top, "bottom": top + 11}


def test_wide_strength_is_not_swallowed_by_the_name():
    words = [
        _word("Calcium", 165),
        _word("Chew‡", 200),
        _word("500", 340, width=20),
        _word("mg", 363),
        _word("60", 471),
        _word("ct", 493),
        _word("$8.00", 533),
    ]
    p = parse_row("1945", words, "Vitamins", 55)
    assert (p.name, p.strength, p.dual_purpose) == ("Calcium Chew", "500 mg", True)


def test_bad_price_stops_ingestion():
    words = [_word("Thing", 165), _word("1", 471), _word("$8", 533)]
    with pytest.raises(IngestError):
        parse_row("1000", words, "Allergy", 11)


@pytest.mark.parametrize(
    ("query", "expected", "never"),
    [
        ("stuffy nose", "Nasal", "Laxative"),
        ("sore throat", "Throat", "Nicotine"),
        ("sore muscles", "Muscle", "Cold Sore"),
        ("bug spray", "Insect", "Nasal"),
        ("vitamin d", "Vitamin D", "Vitamin A"),
        ("can't sleep", "Sleep", "Nicotine"),
        ("something for a cold", "Cold", "Cold Sore"),
        ("cold sore", "Cold Sore", "Cold Formula"),
        ("fever blisters", "Cold Sore", "Aspirin"),
    ],
)
def test_search_finds_the_right_kind_of_item(query, expected, never):
    names = [p.name for p in CATALOG.search(query)]
    assert expected.lower() in names[0].lower()
    assert not [n for n in names if never.lower() in n.lower()]


def test_search_filters():
    found = CATALOG.search("heartburn", SearchFilters(1000, exclude_part_b_d=True), limit=None)
    assert found
    assert all(p.price_cents <= 1000 and not p.part_b_d for p in found)


def test_cart_total_is_exact_and_strict():
    total = CATALOG.total({"2003": 3, "1004": 1}, allowance_cents=3000)
    assert (total.subtotal_cents, total.remaining_cents) == (3375, -375)
    with pytest.raises(KeyError):
        CATALOG.total({"9999": 1})
    with pytest.raises(ValueError):
        CATALOG.total({"2003": 0})


def test_formatting_and_quarters():
    assert format_cents(-125) == "-$1.25"
    assert format_cents(123456) == "$1,234.56"
    assert quarter_end(date(2026, 4, 1)) == date(2026, 6, 30)
    assert quarter_end(date(2026, 12, 31)) == date(2026, 12, 31)
