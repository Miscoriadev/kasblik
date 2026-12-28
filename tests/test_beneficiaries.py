import sqlite3

import pytest

from kasblik.beneficiaries import (
    beneficiary_finder,
    create_categories,
    import_beneficiaries,
    list_categories,
    search_beneficiaries,
)
from kasblik.database import open_database

GROCERIES = {"name": "Groceries", "description": "Food and household supplies from supermarkets"}
TRANSPORT = {"name": "Transport", "description": "Public transport, fuel and parking"}
MARKET = {"name": "Corner Market", "bank_names": ["CORNER MARKET 12", "Corner  Market 34"], "accounts": ["nl00 test 0000 0000 11"], "categories": ["groceries"]}


@pytest.fixture
def categorized(database):
    create_categories(database, [GROCERIES, TRANSPORT])
    return database


def test_categories_are_listed_by_name(database):
    create_categories(database, [TRANSPORT, GROCERIES])
    assert list_categories(database) == [{**GROCERIES, "beneficiaries": 0}, {**TRANSPORT, "beneficiaries": 0}]


@pytest.mark.parametrize(
    "refused",
    [
        {"name": "groceries", "description": "Again"},
        {"name": "  ", "description": "Blank"},
        {"name": "x" * 31, "description": "Too long"},
        {"name": "Travel"},
        {"name": "Travel", "description": "Trips", "colour": "red"},
        "Travel",
    ],
)
def test_a_refused_category_saves_none_of_the_batch(database, refused):
    create_categories(database, [GROCERIES])
    with pytest.raises(ValueError, match=r"categories\[1\]"):
        create_categories(database, [TRANSPORT, refused])
    assert [category["name"] for category in list_categories(database)] == ["Groceries"]


@pytest.mark.parametrize("refused", [[], None, GROCERIES])
def test_categories_must_be_a_non_empty_list(database, refused):
    with pytest.raises(ValueError, match="categories must be a non-empty list"):
        create_categories(database, refused)


def test_category_names_ignore_capitals_beyond_ascii(database):
    create_categories(database, [{"name": "Énergie", "description": "Gas and power"}])
    with pytest.raises(ValueError, match="already exists"):
        create_categories(database, [{"name": "énergie", "description": "Again"}])


def test_a_category_name_of_30_characters_is_accepted(database):
    [category] = create_categories(database, [{"name": "x" * 30, "description": "Just fits"}])
    assert category["name"] == "x" * 30


def test_import_keeps_several_names_and_accounts(categorized):
    [market] = import_beneficiaries(categorized, [MARKET])
    assert market == {
        "id": market["id"],
        "name": "Corner Market",
        "bank_names": ["corner market 12", "corner market 34"],
        "accounts": ["NL00TEST0000000011"],
        "patterns": [],
        "categories": ["Groceries"],
    }
    assert [category["beneficiaries"] for category in list_categories(categorized)] == [1, 0]


def test_import_merges_repeats_and_sorts_lists(categorized):
    [station] = import_beneficiaries(
        categorized,
        [{"name": " Station  Shop ", "bank_names": ["SHOP B", "shop a", "Shop  A"], "categories": ["transport", "Groceries", "TRANSPORT"]}],
    )
    assert station["name"] == "Station Shop"
    assert station["bank_names"] == ["shop a", "shop b"]
    assert station["accounts"] == []
    assert station["categories"] == ["Groceries", "Transport"]


def test_a_linked_category_is_counted_whatever_its_capitals_beyond_ascii(database):
    create_categories(database, [{"name": "Énergie", "description": "Gas and power"}])
    [supplier] = import_beneficiaries(database, [{"name": "Supplier", "bank_names": ["SUPPLIER"], "categories": ["énergie"]}])
    assert supplier["categories"] == ["Énergie"]
    assert list_categories(database)[0]["beneficiaries"] == 1


def test_names_are_matched_before_accounts(categorized):
    railway = {"name": "Railway", "bank_names": ["RAILWAY"], "categories": ["Transport"]}
    market, train = import_beneficiaries(categorized, [MARKET, railway])
    find = beneficiary_finder(categorized)
    assert find("corner market 34", None) == market["id"]
    assert find("Something else", "NL00TEST0000000011") == market["id"]
    assert find("Railway", "NL00TEST0000000011") == train["id"]
    assert find("Corner Market 99", None) is None


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"categories": ["Travel"]}, "create_categories"),
        ({"categories": []}, "category"),
        ({"bank_names": [], "accounts": []}, "bank name or account"),
        ({"bank_names": "KIOSK"}, "list"),
        ({"bank_names": [" "]}, "non-empty"),
        ({"names": ["KIOSK"]}, "names"),
        ({"patterns": ["KIOSK*"]}, "update_beneficiaries"),
        ({"bank_names": ["corner market 12"]}, "Corner Market"),
        ({"name": "corner market"}, "update_beneficiaries"),
        ({"accounts": ["NL00 TEST 0000 0000 11"]}, "Corner Market"),
        ({"name": "RAILWAY"}, "update_beneficiaries"),
        ({"bank_names": ["railway"]}, "Railway"),
    ],
)
def test_a_refused_beneficiary_saves_none_of_the_batch(categorized, changes, message):
    import_beneficiaries(categorized, [MARKET])
    railway = {"name": "Railway", "bank_names": ["RAILWAY"], "categories": ["Transport"]}
    kiosk = {"name": "Kiosk", "bank_names": ["KIOSK"], "categories": ["Groceries"], **changes}
    with pytest.raises(ValueError, match=r"beneficiaries\[1\]") as refusal:
        import_beneficiaries(categorized, [railway, kiosk])
    assert message in str(refusal.value)
    assert beneficiary_finder(categorized)("RAILWAY", None) is None


@pytest.mark.parametrize("refused", [[], None, MARKET])
def test_beneficiaries_must_be_a_non_empty_list(categorized, refused):
    with pytest.raises(ValueError, match="beneficiaries must be a non-empty list"):
        import_beneficiaries(categorized, refused)


def test_a_beneficiary_must_be_an_object(categorized):
    with pytest.raises(ValueError, match=r"beneficiaries\[0\]"):
        import_beneficiaries(categorized, ["Kiosk"])


@pytest.mark.parametrize("text", ["corner", "MARKET 34", "TEST 0000", "test00000000"])
def test_search_finds_names_and_accounts(categorized, text):
    import_beneficiaries(categorized, [MARKET])
    assert [beneficiary["name"] for beneficiary in search_beneficiaries(categorized, text)] == ["Corner Market"]


def test_search_sorts_by_name(categorized):
    import_beneficiaries(
        categorized,
        [{"name": name, "bank_names": [f"{name} shop"], "categories": ["Groceries"]} for name in ["delta", "Alpha"]],
    )
    assert [beneficiary["name"] for beneficiary in search_beneficiaries(categorized, "shop")] == ["Alpha", "delta"]


def test_search_takes_text_literally(categorized):
    import_beneficiaries(categorized, [MARKET])
    assert search_beneficiaries(categorized, "%") == []
    with pytest.raises(ValueError):
        search_beneficiaries(categorized, " ")


def test_an_older_database_gets_the_new_tables(tmp_path, monkeypatch):
    path = tmp_path / "older.db"
    with sqlite3.connect(path) as older:
        older.execute("CREATE TABLE accounts (id TEXT PRIMARY KEY, source TEXT NOT NULL, bank TEXT NOT NULL, name TEXT, iban TEXT, currency TEXT)")
        older.execute("INSERT INTO accounts VALUES ('main', 'enable_banking', 'Test Bank', 'J. Doe', NULL, 'EUR')")
    monkeypatch.setattr("kasblik.database.DATABASE", str(path))
    opened = open_database()
    assert list_categories(opened) == []
    assert opened.execute("SELECT name FROM accounts").fetchone()[0] == "J. Doe"
