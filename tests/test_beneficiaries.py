import sqlite3

import pytest

from kasblik.beneficiaries import create_categories, list_categories
from kasblik.database import open_database

GROCERIES = {"name": "Groceries", "description": "Food and household supplies from supermarkets"}
TRANSPORT = {"name": "Transport", "description": "Public transport, fuel and parking"}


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


def test_an_older_database_gets_the_new_tables(tmp_path, monkeypatch):
    path = tmp_path / "older.db"
    with sqlite3.connect(path) as older:
        older.execute("CREATE TABLE accounts (id TEXT PRIMARY KEY, source TEXT NOT NULL, bank TEXT NOT NULL, name TEXT, iban TEXT, currency TEXT)")
        older.execute("INSERT INTO accounts VALUES ('main', 'enable_banking', 'Test Bank', 'J. Doe', NULL, 'EUR')")
    monkeypatch.setattr("kasblik.database.DATABASE", str(path))
    opened = open_database()
    assert list_categories(opened) == []
    assert opened.execute("SELECT name FROM accounts").fetchone()[0] == "J. Doe"
