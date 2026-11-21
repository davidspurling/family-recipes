"""
Recipe categories: the list an admin manages on the Recipe Categories page,
in menu order (recipe_category_tbl).

Each recipe keeps its category's name in its own JSON (recipeCategory, the
standard recipe field), so renaming a category updates the recipes in it.
The edit-history trigger ignores a change to the category alone, so a
rename doesn't add a history version to every recipe.

Names are compared ignoring capitals: "desserts" and "Desserts" are the
same category.

Each function that reads or changes the database takes an open
connection (con).
"""
import sqlite3

import config

NAME_MAX = 40

# recipes whose category is the given one (any capitals); skips broken JSON
_IN_CATEGORY = ("json_valid(recipe_json) AND "
                "json_extract(recipe_json, '$.recipeCategory') = ? COLLATE NOCASE")


# ---------------------------------------------------------------- starting list
def add_starting_list(con):
    """A database without a category list gets the usual ones plus any its
    recipes already use. Only when the list is empty, so categories an admin
    removed never come back."""
    if con.execute("SELECT COUNT(*) FROM recipe_category_tbl").fetchone()[0]:
        return
    names = []
    for name in config.STARTING_CATEGORIES:
        if name.strip() and name.lower() not in (n.lower() for n in names):
            names.append(name.strip())
    used = [row[0] for row in con.execute(
       "SELECT DISTINCT json_extract(recipe_json, '$.recipeCategory') FROM recipe_tbl "
       "WHERE json_valid(recipe_json)")]
    for name in sorted((u.strip() for u in used if isinstance(u, str) and u.strip()), key=str.lower):
        if name.lower() not in (n.lower() for n in names):
            names.append(name)
    con.executemany("INSERT INTO recipe_category_tbl (category_name, position) VALUES (?, ?)",
                    [(name, i) for i, name in enumerate(names)])
    con.commit()


# ---------------------------------------------------------------- reading
def names(con):
    """The categories in menu order (the usual ones if the table isn't there yet)."""
    try:
        rows = con.execute("SELECT category_name FROM recipe_category_tbl ORDER BY position, category_name").fetchall()
    except sqlite3.OperationalError:
        return list(config.STARTING_CATEGORIES)
    return [r[0] for r in rows] or list(config.STARTING_CATEGORIES)


def matching(name, category_names):
    """The listed category with this name, ignoring capitals (None if not listed)."""
    if not isinstance(name, str):
        return None
    for listed in category_names:
        if listed.lower() == name.strip().lower():
            return listed
    return None


def recipe_counts(con):
    """{category name as recipes have it: number of recipes}"""
    rows = con.execute("SELECT json_extract(recipe_json, '$.recipeCategory'), COUNT(*) FROM recipe_tbl "
                       "WHERE json_valid(recipe_json) GROUP BY 1").fetchall()
    counts = {}
    for name, count in rows:
        if isinstance(name, str) and name.strip():
            counts[name] = counts.get(name, 0) + count
    return counts


def count_for(name, counts):
    return sum(n for used, n in counts.items() if used.lower() == name.lower())


def not_listed(con):
    """Categories recipes use that aren't on the list, with their recipe counts
    (e.g. a deleted recipe restored after its category was removed)."""
    listed = [n.lower() for n in names(con)]
    off = {}
    for used, count in recipe_counts(con).items():
        if used.strip().lower() not in listed:
            off[used] = off.get(used, 0) + count
    return off


# ---------------------------------------------------------------- changing
def add(con, name):
    with con:
        position = con.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM recipe_category_tbl").fetchone()[0]
        con.execute("INSERT INTO recipe_category_tbl (category_name, position) VALUES (?, ?)", (name, position))


def move_recipes(con, old, new):
    """Put every recipe in category old (any capitals) into new. Returns how many."""
    return con.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.recipeCategory', ?) "
                       f"WHERE {_IN_CATEGORY}", (new, old)).rowcount


def rename(con, old, new):
    """Rename a category, and its recipes. If new is another category already,
    the two are merged. Returns how many recipes changed."""
    with con:
        other = con.execute("SELECT category_name FROM recipe_category_tbl WHERE category_name = ? "
                            "AND category_name <> ? COLLATE NOCASE", (new, old)).fetchone()
        if other:
            moved = move_recipes(con, old, other[0])
            con.execute("DELETE FROM recipe_category_tbl WHERE category_name = ?", (old,))
        else:
            moved = move_recipes(con, old, new)
            con.execute("UPDATE recipe_category_tbl SET category_name = ? WHERE category_name = ?", (new, old))
    return moved


def remove(con, name, move_to=None):
    """Take a category off the list, first moving its recipes (if any) to
    move_to. Also works for a category recipes use that isn't listed.
    Returns how many recipes moved."""
    moved = 0
    with con:
        if move_to:
            moved = move_recipes(con, name, move_to)
        con.execute("DELETE FROM recipe_category_tbl WHERE category_name = ?", (name,))
    return moved


def move(con, name, step):
    """Move a category up (step -1) or down (step +1) the menu."""
    order = names(con)
    listed = matching(name, order)
    if listed is None:
        return
    i = order.index(listed)
    j = i + step
    if not 0 <= j < len(order):
        return
    order[i], order[j] = order[j], order[i]
    with con:
        con.executemany("UPDATE recipe_category_tbl SET position = ? WHERE category_name = ?",
                        [(pos, n) for pos, n in enumerate(order)])
