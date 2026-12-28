from kasblik.cash_flows import TRADING212_DEPOSIT, UNKNOWN_PARTY, load_card_flows, load_cash_flows
from kasblik.model import household_keys, is_household

CATEGORY_NAME_MAX_LENGTH = 30
UNCATEGORIZED_MAX_LIMIT = 100
DESCRIPTIONS_PER_PAYEE = 3
IMPORT_FIELDS = {"name", "bank_names", "accounts", "categories"}
IDENTIFIER_FIELDS = {"name": "bank_names", "account": "accounts", "pattern": "patterns"}


def checked_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty text")
    return " ".join(value.split())


def create_categories(database, categories):
    if not isinstance(categories, list) or not categories:
        raise ValueError("categories must be a non-empty list")
    with database:
        taken_names = {category["name"].lower() for category in list_categories(database)}
        for index, category in enumerate(categories):
            label = f"categories[{index}]"
            if not isinstance(category, dict) or set(category) != {"name", "description"}:
                raise ValueError(f"{label} must have a name and a description, and nothing else")
            name = checked_text(category["name"], f"{label} name")
            description = checked_text(category["description"], f"{label} description")
            if len(name) > CATEGORY_NAME_MAX_LENGTH:
                raise ValueError(f"{label} name must be at most {CATEGORY_NAME_MAX_LENGTH} characters")
            if name.lower() in taken_names:
                raise ValueError(f"{label}: category {name} already exists")
            database.execute("INSERT INTO categories (name, description) VALUES (?, ?)", (name, description))
            taken_names.add(name.lower())
    return list_categories(database)


def list_categories(database):
    categories = database.execute(
        "SELECT name, description, "
        "(SELECT COUNT(*) FROM beneficiary_categories WHERE category_name = categories.name) AS beneficiaries "
        "FROM categories"
    )
    return sorted((dict(category) for category in categories), key=lambda category: category["name"].lower())


def normalized_name(name):
    return " ".join(name.split()).lower()


def normalized_account(account):
    return "".join(account.split()).upper()


def refuse_repeat_within_batch(label, kind, value, owner_id, batch_ids):
    if owner_id in batch_ids:
        raise ValueError(f'{label}: {kind} "{value}" is already used by beneficiaries[{batch_ids.index(owner_id)}]')


def checked_name(database, value, label, batch_ids):
    name = checked_text(value, f"{label} name")
    for beneficiary in database.execute("SELECT id, name FROM beneficiaries"):
        if normalized_name(beneficiary["name"]) == normalized_name(name):
            refuse_repeat_within_batch(label, "name", name, beneficiary["id"], batch_ids)
            raise ValueError(
                f"{label}: {beneficiary['name']} already exists (id {beneficiary['id']}); use update_beneficiaries to change it"
            )
    return name


def checked_identifiers(values, label, normalized):
    if not isinstance(values, list):
        raise ValueError(f"{label} must be a list")
    return sorted({normalized(checked_text(value, f"{label} entry")) for value in values})


def checked_categories(database, values, label):
    if not isinstance(values, list) or not values:
        raise ValueError(f"{label} needs a list with at least one category")
    spellings = {category["name"].lower(): category["name"] for category in list_categories(database)}
    chosen = set()
    for value in values:
        name = checked_text(value, f"{label} entry")
        if name.lower() not in spellings:
            raise ValueError(f"{label}: category {name} does not exist; add it with create_categories first")
        chosen.add(spellings[name.lower()])
    return sorted(chosen)


def add_identifiers(database, beneficiary_id, kind, values, label, batch_ids):
    for value in values:
        owner = database.execute(
            "SELECT id, name FROM beneficiaries JOIN beneficiary_identifiers ON beneficiary_id = id "
            "WHERE kind = ? AND value = ?",
            (kind, value),
        ).fetchone()
        if owner:
            refuse_repeat_within_batch(label, kind, value, owner["id"], batch_ids)
            raise ValueError(f'{label}: {kind} "{value}" already belongs to {owner["name"]} (id {owner["id"]})')
        database.execute(
            "INSERT INTO beneficiary_identifiers (kind, value, beneficiary_id) VALUES (?, ?, ?)",
            (kind, value, beneficiary_id),
        )


def read_beneficiaries(database):
    beneficiaries = {
        row["id"]: {**dict(row), **{field: [] for field in IDENTIFIER_FIELDS.values()}, "categories": []}
        for row in database.execute("SELECT id, name FROM beneficiaries")
    }
    for row in database.execute("SELECT beneficiary_id, kind, value FROM beneficiary_identifiers ORDER BY value"):
        beneficiaries[row["beneficiary_id"]][IDENTIFIER_FIELDS[row["kind"]]].append(row["value"])
    linked_categories = database.execute("SELECT beneficiary_id, category_name FROM beneficiary_categories")
    for row in sorted(linked_categories, key=lambda row: row["category_name"].lower()):
        beneficiaries[row["beneficiary_id"]]["categories"].append(row["category_name"])
    return beneficiaries


def import_beneficiaries(database, beneficiaries):
    if not isinstance(beneficiaries, list) or not beneficiaries:
        raise ValueError("beneficiaries must be a non-empty list")
    imported_ids = []
    with database:
        for index, beneficiary in enumerate(beneficiaries):
            label = f"beneficiaries[{index}]"
            if not isinstance(beneficiary, dict):
                raise ValueError(f"{label} must be an object")
            if "patterns" in beneficiary:
                raise ValueError(f"{label}: patterns can't be imported; add them with update_beneficiaries")
            unknown_fields = set(beneficiary) - IMPORT_FIELDS
            if unknown_fields:
                raise ValueError(f"{label} has unknown fields: {', '.join(sorted(map(str, unknown_fields)))}")
            name = checked_name(database, beneficiary.get("name"), label, imported_ids)
            bank_names = checked_identifiers(beneficiary.get("bank_names", []), f"{label} bank_names", normalized_name)
            accounts = checked_identifiers(beneficiary.get("accounts", []), f"{label} accounts", normalized_account)
            categories = checked_categories(database, beneficiary.get("categories"), f"{label} categories")
            if not bank_names and not accounts:
                raise ValueError(f"{label} needs at least one bank name or account")
            beneficiary_id = database.execute("INSERT INTO beneficiaries (name) VALUES (?)", (name,)).lastrowid
            add_identifiers(database, beneficiary_id, "name", bank_names, label, imported_ids)
            add_identifiers(database, beneficiary_id, "account", accounts, label, imported_ids)
            database.executemany(
                "INSERT INTO beneficiary_categories (beneficiary_id, category_name) VALUES (?, ?)",
                [(beneficiary_id, category) for category in categories],
            )
            imported_ids.append(beneficiary_id)
    saved = read_beneficiaries(database)
    return [saved[beneficiary_id] for beneficiary_id in imported_ids]


def search_beneficiaries(database, text):
    text = checked_text(text, "text")
    matches = [
        beneficiary
        for beneficiary in read_beneficiaries(database).values()
        if any(
            normalized_name(text) in normalized_name(name)
            for name in [beneficiary["name"], *beneficiary["bank_names"], *beneficiary["patterns"]]
        )
        or any(normalized_account(text) in account for account in beneficiary["accounts"])
    ]
    return sorted(matches, key=lambda beneficiary: beneficiary["name"].lower())


def beneficiary_finder(database):
    owners = {
        (row["kind"], row["value"]): row["beneficiary_id"]
        for row in database.execute("SELECT kind, value, beneficiary_id FROM beneficiary_identifiers")
    }

    def find(party, account):
        found = owners.get(("name", normalized_name(party)))
        if found is None and account:
            return owners.get(("account", normalized_account(account)))
        return found

    return find


def expenditures(database):
    household = household_keys(database)
    return [
        cash_flow
        for cash_flow in [*load_cash_flows(database), *load_card_flows(database)]
        if cash_flow["cents"] < 0 and cash_flow["party"] != TRADING212_DEPOSIT and not is_household(cash_flow["party"], household)
    ]


def uncategorized_expenditures(database, limit=10):
    if type(limit) is not int or not 1 <= limit <= UNCATEGORIZED_MAX_LIMIT:
        raise ValueError(f"limit must be a whole number from 1 to {UNCATEGORIZED_MAX_LIMIT}")
    find = beneficiary_finder(database)
    payments_per_payee = {}
    payee_names_per_account = {}
    payments_without_name = 0
    for payment in sorted(expenditures(database), key=lambda payment: payment["date"], reverse=True):
        payee_name = normalized_name(payment["party"])
        has_name = payee_name not in ("", UNKNOWN_PARTY)
        account = payment["counterparty_account"]
        if has_name and account:
            payee_names_per_account.setdefault(normalized_account(account), set()).add(payee_name)
        if find(payment["party"], account) is not None:
            continue
        if has_name:
            payments_per_payee.setdefault(payee_name, []).append(payment)
        else:
            payments_without_name += 1
    payees = []
    for payee_name, payments in sorted(
        payments_per_payee.items(),
        key=lambda item: (-len(item[1]), sum(payment["cents"] for payment in item[1]), item[0]),
    ):
        accounts = {normalized_account(payment["counterparty_account"]) for payment in payments if payment["counterparty_account"]}
        descriptions = dict.fromkeys(payment["description"] for payment in payments if payment["description"])
        payees.append(
            {
                "name": payments[0]["party"],
                "payments": len(payments),
                "total_cents": sum(payment["cents"] for payment in payments),
                "first_date": payments[-1]["date"].isoformat(),
                "last_date": payments[0]["date"].isoformat(),
                "descriptions": list(descriptions)[:DESCRIPTIONS_PER_PAYEE],
                "accounts": [
                    {"account": account, "other_payee_names": len(payee_names_per_account[account] - {payee_name})}
                    for account in sorted(accounts)
                ],
            }
        )
    return {"payees": payees[:limit], "remaining": len(payees[limit:]), "payments_without_name": payments_without_name}
