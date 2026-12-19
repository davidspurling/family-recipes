"""
The nutrition estimate on a recipe's nutrition page.

Uses the recipe-nutrition package (with its ingredient-parser-nlp adapter)
and its USDA FoodData Central file (config.NUTRITION_DB). Both are
optional, like the recipe scaler: without them recipe pages have no
nutrition button.

The estimate is worked out each time the page opens, from the recipe's
ingredient lines as written. Logged-in people can fix it for every recipe:
the food for an ingredient name ("flour" -> all-purpose flour), or the
grams in one unit of a food ("1 can" of cherry pie filling = 595 g). Those
fixes live in this site's database (nutrition_food_tbl, nutrition_size_tbl)
on top of the package's own table.
"""
import copy
import importlib.util
import itertools
import os
from datetime import datetime

import config
from helpers import ingredient_lines, parser_lock, recipe_lines

# Recipes in these categories aren't food (stain remover, weed killer).
SKIP_CATEGORIES = ("household stuff",)

# What the page shows, in order: (key in the package's results, label, unit)
SHOWN = (
    ("energy_kcal", "Calories", ""),
    ("fat_g", "Fat", "g"),
    ("saturated_fat_g", "Saturated fat", "g"),
    ("carbs_g", "Carbohydrates", "g"),
    ("fiber_g", "Fiber", "g"),
    ("sugars_g", "Sugars", "g"),
    ("protein_g", "Protein", "g"),
    ("sodium_mg", "Sodium", "mg"),
)
# Shown indented under the line before them
SUB_KEYS = ("saturated_fat_g", "fiber_g", "sugars_g")

NO_NAME = "no ingredient name"
# Words of a search used (more would make the fewer-words retry slow)
MAX_SEARCH_WORDS = 6
MAX_GRAMS = 100000


class FixError(Exception):
    """A fix that can't be saved; the message says why, for the person."""


def available():
    """True when the package, its parser and the USDA file are all here."""
    for package in ("recipe_nutrition", "ingredient_parser"):
        if importlib.util.find_spec(package) is None:
            return False
    return os.path.isfile(config.NUTRITION_DB)


def for_recipe(recipe):
    """False for recipes that aren't food (see SKIP_CATEGORIES)."""
    return str(recipe.get("recipeCategory") or "").strip().lower() not in SKIP_CATEGORIES


# ---------------------------------------------------------------- the estimate
_default_overrides = None


def default_overrides():
    """The package's own override table (read once, never changed)."""
    global _default_overrides
    if _default_overrides is None:
        from recipe_nutrition.overrides import load_default_overrides
        _default_overrides = load_default_overrides()
    return _default_overrides


def overrides_with_fixes(con):
    """The package's table with this site's fixes on top."""
    overrides = copy.deepcopy(default_overrides())
    for name, fdc_id in con.execute("SELECT name, fdc_id FROM nutrition_food_tbl"):
        overrides.set_food(name, fdc_id)
    for fdc_id, unit, grams in con.execute("SELECT fdc_id, unit, grams FROM nutrition_size_tbl"):
        overrides.set_size(fdc_id, unit, grams)
    return overrides


def estimate(recipe, con):
    """The recipe's estimate for the nutrition page.

    Returns {"totals": {key: whole-recipe amount}, "lines": [...],
    "not_counted": [line, ...]}. Each line is a dict: text, counted,
    reason, food (USDA description), grams, kcal, name (the ingredient
    name fixes are saved under), fdc_id, and weight_unit (the unit a
    "Set weight" fix would give grams for, or None).
    """
    from recipe_nutrition.adapters.ingredient_parser_nlp import parse_line
    from recipe_nutrition.calculate import ENERGY_KEY, analyze_line
    from recipe_nutrition.foods import FoodDatabase
    from recipe_nutrition.units import normalize_unit

    overrides = overrides_with_fixes(con)
    totals = {key: 0.0 for key, label, unit in SHOWN}
    lines = []
    db = FoodDatabase(config.NUTRITION_DB)
    try:
        for entry in recipe_lines.items(recipe.get("recipeIngredient")):
            if entry["heading"]:
                continue
            with parser_lock.LOCK:
                item = parse_line(ingredient_lines.for_parser(entry["text"]))
            if item is None:
                lines.append(line_dict(entry["text"], reason=NO_NAME))
                continue
            try:
                result = analyze_line(item, db, overrides)
            except ValueError as e:
                # A fix naming a food the USDA file no longer has (e.g. after
                # a new USDA release): this line can't be counted, the rest can
                line = line_dict(entry["text"], reason=str(e), name=item.name.strip(" .").lower())
                lines.append(line)
                continue
            line = line_dict(entry["text"], reason=result.reason, name=item.name.strip(" .").lower(),
                             fdc_id=result.fdc_id, food=result.description)
            if result.counted:
                line["counted"] = True
                line["grams"] = result.grams
                line["kcal"] = result.nutrients.get(ENERGY_KEY)
                for key in totals:
                    totals[key] += result.nutrients.get(key, 0.0)
            elif result.fdc_id is not None and item.quantity is not None:
                # Matched and has an amount, but can't be weighed: grams per unit fix it
                line["weight_unit"] = normalize_unit(item.unit) or "count"
            lines.append(line)
    finally:
        db.close()
    return {"totals": totals, "lines": lines,
            "not_counted": [line for line in lines if not line["counted"]]}


def line_dict(text, reason=None, name=None, fdc_id=None, food=None):
    return {"text": text, "counted": False, "reason": reason, "name": name, "fdc_id": fdc_id,
            "food": food, "grams": None, "kcal": None, "weight_unit": None}


# ---------------------------------------------------------------- finding foods
def search(query, limit=20):
    """USDA foods for the Change box: {"all_words": bool, "foods": [{"fdc_id",
    "description", "kcal"}]} (kcal per 100 g, or None).

    Foods with every word come first. When none has them all, the search
    leaves out one word at a time, then two, and so on ("chicken bouillon
    powder" finds "Soup, chicken broth or bouillon, dry"); all_words is
    then False, so the page can say so.
    """
    from recipe_nutrition.calculate import ENERGY_KEY, nutrients_per_100g
    from recipe_nutrition.foods import FoodDatabase

    words = str(query or "")[:100].split()[:MAX_SEARCH_WORDS]
    db = FoodDatabase(config.NUTRITION_DB)
    try:
        foods = []
        all_words = True
        for size in range(len(words), 0, -1):
            foods = foods_with_words(db, words, size, limit)
            if foods:
                all_words = size == len(words)
                break
        found = []
        for food in foods:
            per_100g, notes = nutrients_per_100g(db.nutrients(food.fdc_id), {})
            found.append({"fdc_id": food.fdc_id, "description": food.description,
                          "kcal": per_100g.get(ENERGY_KEY)})
        return {"all_words": all_words, "foods": found}
    finally:
        db.close()


def foods_with_words(db, words, size, limit):
    """Foods that have some `size` of the words, each food once, at most
    limit. Choices that keep the last words come first: in an ingredient
    name the main word is usually last ("granulated garlic")."""
    found = []
    seen = set()
    for chosen in itertools.combinations(reversed(words), size):
        chosen = reversed(chosen)       # back in the query's order
        for food in db.search(" ".join(chosen), limit=limit):
            if food.fdc_id not in seen:
                seen.add(food.fdc_id)
                found.append(food)
        if len(found) >= limit:
            break
    return found[:limit]


def food_description(fdc_id):
    """The USDA food's description, or None if the file doesn't have it."""
    from recipe_nutrition.foods import FoodDatabase

    db = FoodDatabase(config.NUTRITION_DB)
    try:
        food = db.food(fdc_id)
    finally:
        db.close()
    if food is None:
        return None
    return food.description


# ---------------------------------------------------------------- saving fixes
def save_food(con, name, fdc_id, by):
    """Use this food for every line naming the ingredient. Returns the
    food's description (for the activity log); FixError if it can't."""
    name = str(name or "").strip(" .").lower()
    if not name:
        raise FixError("Which ingredient? The name is missing.")
    fdc_id = whole_number(fdc_id, "Pick a food from the list.")
    description = food_description(fdc_id)
    if description is None:
        raise FixError("That food isn't in the USDA data - pick another.")
    with con:
        con.execute("INSERT OR REPLACE INTO nutrition_food_tbl (name, fdc_id, changed_by, changed_at) "
                    "VALUES (?, ?, ?, ?)", (name, fdc_id, by, now()))
    return description


def save_size(con, fdc_id, unit, grams, by):
    """Grams in one unit of a food, for every recipe. Returns the food's
    description; FixError if it can't."""
    from recipe_nutrition.units import normalize_unit

    fdc_id = whole_number(fdc_id, "Which food? It's missing.")
    unit = str(unit or "").strip().lower()
    if unit != "count":
        unit = normalize_unit(unit)
    if not unit:
        raise FixError("Which unit? It's missing.")
    try:
        grams = float(grams)
    except (TypeError, ValueError):
        raise FixError("Grams must be a number, like 595.") from None
    if not 0 < grams <= MAX_GRAMS:
        raise FixError("Grams must be more than 0.")
    description = food_description(fdc_id)
    if description is None:
        raise FixError("That food isn't in the USDA data.")
    with con:
        con.execute("INSERT OR REPLACE INTO nutrition_size_tbl (fdc_id, unit, grams, changed_by, changed_at) "
                    "VALUES (?, ?, ?, ?, ?)", (fdc_id, unit, grams, by, now()))
    return description


def whole_number(value, problem):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise FixError(problem) from None


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
