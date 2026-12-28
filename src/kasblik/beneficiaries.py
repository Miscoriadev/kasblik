CATEGORY_NAME_MAX_LENGTH = 30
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


def checked_name(database, value, label):
    name = checked_text(value, f"{label} name")
    for beneficiary in database.execute("SELECT id, name FROM beneficiaries"):
        if normalized_name(beneficiary["name"]) == normalized_name(name):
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


def add_identifiers(database, beneficiary_id, kind, values, label):
    for value in values:
        owner = database.execute(
            "SELECT id, name FROM beneficiaries JOIN beneficiary_identifiers ON beneficiary_id = id "
            "WHERE kind = ? AND value = ?",
            (kind, value),
        ).fetchone()
        if owner:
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
    for row in database.execute("SELECT beneficiary_id, category_name FROM beneficiary_categories ORDER BY category_name"):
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
            name = checked_name(database, beneficiary.get("name"), label)
            bank_names = checked_identifiers(beneficiary.get("bank_names", []), f"{label} bank_names", normalized_name)
            accounts = checked_identifiers(beneficiary.get("accounts", []), f"{label} accounts", normalized_account)
            categories = checked_categories(database, beneficiary.get("categories"), f"{label} categories")
            if not bank_names and not accounts:
                raise ValueError(f"{label} needs at least one bank name or account")
            beneficiary_id = database.execute("INSERT INTO beneficiaries (name) VALUES (?)", (name,)).lastrowid
            add_identifiers(database, beneficiary_id, "name", bank_names, label)
            add_identifiers(database, beneficiary_id, "account", accounts, label)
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
