CATEGORY_NAME_MAX_LENGTH = 30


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
