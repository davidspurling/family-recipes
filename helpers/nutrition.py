"""
The nutrition estimate on a recipe's nutrition page.

Uses the recipe-nutrition package (with its ingredient-parser-nlp adapter)
and its USDA FoodData Central file (config.NUTRITION_DB). Both are
optional, like the recipe scaler: without them recipe pages have no
nutrition button.

The estimate is worked out each time the page opens, from the recipe's
ingredient lines as written. Logged-in people can fix it for every recipe:
the food for an ingredient name ("flour" -> all-purpose flour), or the
grams in one unit of a food ("1 can" of cherry pie filling = 595 g), or a
food typed in from its nutrition label when USDA has no good match. Those
fixes live in this site's database (nutrition_food_tbl, nutrition_size_tbl,
nutrition_label_tbl) on top of the package's own table.
"""
import copy
import importlib.util
import itertools
import math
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

# The "Add from label" form's numbers, per serving, in the package's names:
# (form field and column, label, unit)
LABEL_FIELDS = (
    ("calories", "Calories", ""),
    ("fat_g", "Total fat", "g"),
    ("saturated_fat_g", "Saturated fat", "g"),
    ("cholesterol_mg", "Cholesterol", "mg"),
    ("sodium_mg", "Sodium", "mg"),
    ("carbs_g", "Total carbohydrate", "g"),
    ("fiber_g", "Dietary fiber", "g"),
    ("sugars_g", "Total sugars", "g"),
    ("protein_g", "Protein", "g"),
)
LABEL_COLUMNS = ("name", "food_name", "serving_grams", "serving") + tuple(f[0] for f in LABEL_FIELDS)
MAX_NAME = 100
# Calories in a gram of pure fat; nothing has more
MAX_KCAL_PER_GRAM = 9

NO_NAME = "no ingredient name"
# Lines the estimate doesn't try to weigh: they're listed as "not measured"
# and left out of the "not counted" count. A line with no amount ("salt, to
# taste") has nothing to weigh; kitchen supplies aren't food.
NO_AMOUNT = "no amount"
NOT_FOOD = "not a food"
NOT_FOOD_WORDS = ("parchment paper", "wax paper", "waxed paper", "aluminum foil", "plastic wrap",
                  "thermometer", "cupcake liner", "baking cup", "oven bag", "turkey bag", "oven safe bag",
                  "toothpick", "skewer")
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
    for row in labels(con).values():
        overrides.set_custom_food(row["name"], label_food(row))
    return overrides


def labels(con):
    """{ingredient name: its label row as a dict} for the label fixes."""
    columns = ", ".join(LABEL_COLUMNS)
    result = {}
    for values in con.execute(f"SELECT {columns} FROM nutrition_label_tbl ORDER BY name"):
        row = dict(zip(LABEL_COLUMNS, values))
        result[row["name"]] = row
    return result


def label_food(row):
    """The package's custom food for one label row."""
    from recipe_nutrition.custom import from_label

    values = {}
    for key, label, unit in LABEL_FIELDS:
        values[key] = row[key]
    return from_label(row["food_name"], row["serving_grams"], row["serving"], **values)


def estimate(recipe, con):
    """The recipe's estimate for the nutrition page.

    Returns {"totals": {key: whole-recipe amount}, "lines": [...],
    "not_counted": [line, ...], "not_measured": [line, ...]}. Lines with
    no amount or that aren't food are "not measured" (measured False), and
    not in "not_counted". Each line is a dict: text, counted, measured,
    reason, food (USDA description), grams, kcal, name (the ingredient
    name fixes are saved under), fdc_id, label (True when the food was
    typed in from its label), and weight_unit (the unit a "Set weight" fix
    would give grams for, or None).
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
            name = item.name.strip(" .").lower()
            if is_not_food(name):
                lines.append(not_measured(line_dict(entry["text"], reason=NOT_FOOD, name=name)))
                continue
            if item.quantity is None:
                lines.append(not_measured(line_dict(entry["text"], reason=NO_AMOUNT, name=name)))
                continue
            try:
                result = analyze_line(item, db, overrides)
            except ValueError as e:
                # A fix naming a food the USDA file no longer has (e.g. after
                # a new USDA release): this line can't be counted, the rest can
                line = line_dict(entry["text"], reason=str(e), name=name)
                lines.append(line)
                continue
            line = line_dict(entry["text"], reason=result.reason, name=name,
                             fdc_id=result.fdc_id, food=result.description)
            line["label"] = result.custom is not None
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
            "not_counted": [line for line in lines if line["measured"] and not line["counted"]],
            "not_measured": [line for line in lines if not line["measured"]]}


def is_not_food(name):
    """True if the ingredient name is a kitchen supply, such as parchment paper."""
    for words in NOT_FOOD_WORDS:
        if words in name:
            return True
    return False


def not_measured(line):
    """The line dict marked as not measured."""
    line["measured"] = False
    return line


def line_dict(text, reason=None, name=None, fdc_id=None, food=None):
    return {"text": text, "counted": False, "measured": True, "reason": reason, "name": name, "fdc_id": fdc_id,
            "food": food, "grams": None, "kcal": None, "weight_unit": None, "label": False}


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
        # The newest fix for a name wins: a USDA food replaces a label
        con.execute("DELETE FROM nutrition_label_tbl WHERE name = ?", (name,))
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


def save_label(con, name, form, by):
    """A food typed in from its nutrition label, for every line naming the
    ingredient. form: the "Add from label" fields (food_name,
    serving_grams, serving and LABEL_FIELDS), as text. Returns the saved
    row; FixError if it can't be saved.
    """
    from recipe_nutrition.custom import CustomFoodError

    name = str(name or "").strip(" .").lower()
    if not name:
        raise FixError("Which ingredient? The name is missing.")
    row = {"name": name}
    row["food_name"] = " ".join(str(form.get("food_name") or "").split())
    if not row["food_name"]:
        raise FixError("Give the food a name, like the one on its package.")
    if len(row["food_name"]) > MAX_NAME:
        raise FixError(f"The food's name can be at most {MAX_NAME} characters.")
    row["serving_grams"] = label_number(form.get("serving_grams"), "Serving size")
    if row["serving_grams"] is None:
        raise FixError("Serving size in grams is missing: it's on the label, like \"(30g)\".")
    if not 0 < row["serving_grams"] <= MAX_GRAMS:
        raise FixError("Serving size must be more than 0 grams.")
    row["serving"] = " ".join(str(form.get("serving") or "").split()) or None
    if row["serving"] is not None and len(row["serving"]) > MAX_NAME:
        raise FixError(f"The serving can be at most {MAX_NAME} characters.")
    for key, label, unit in LABEL_FIELDS:
        row[key] = label_number(form.get(key), label)
    if row["calories"] is None:
        raise FixError("Calories are missing.")
    check_label(row)
    try:
        label_food(row)
    except CustomFoodError as e:
        # The package's own checks (e.g. a serving with no unit), without its "name: " start
        message = str(e).removeprefix(f"{row['food_name']}: ")
        raise FixError(f"{message[0].upper()}{message[1:]}.") from None

    columns = LABEL_COLUMNS + ("changed_by", "changed_at")
    values = [row[column] for column in LABEL_COLUMNS] + [by, now()]
    with con:
        con.execute(f"INSERT OR REPLACE INTO nutrition_label_tbl ({', '.join(columns)}) "
                    f"VALUES ({', '.join('?' for _ in columns)})", values)
        con.execute("DELETE FROM nutrition_food_tbl WHERE name = ?", (name,))
        # Other names that use the same food get these numbers too
        updates = ", ".join(f"{column} = ?" for column in LABEL_COLUMNS[2:])
        con.execute(f"UPDATE nutrition_label_tbl SET {updates} WHERE lower(food_name) = lower(?) AND name != ?",
                    [row[column] for column in LABEL_COLUMNS[2:]] + [row["food_name"], name])
    return row


def label_number(value, label):
    """A label value as a number, None when blank; FixError if it isn't one."""
    text = ""
    if value is not None:
        text = str(value).strip().lower()
    for unit in ("mg", "g"):
        if text.endswith(unit):
            text = text[:-len(unit)].strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        raise FixError(f"{label} must be a number, like 12 or 0.5.") from None
    if not math.isfinite(number) or number < 0:
        raise FixError(f"{label} must be 0 or more.")
    return number


def check_label(row):
    """Numbers that can't all be right on one label: FixError with why.
    Labels round, so the checks leave a little room."""
    grams = row["serving_grams"]
    weighed = 0.0
    for key in ("fat_g", "carbs_g", "protein_g"):
        if row[key] is not None:
            weighed += row[key]
    if weighed > grams + 2:
        raise FixError(f"Fat, carbohydrate and protein add up to {weighed:g} g, more than the "
                       f"{grams:g} g serving. Check the serving size.")
    if row["calories"] > MAX_KCAL_PER_GRAM * grams + 5:
        raise FixError(f"{row['calories']:g} calories is too many for {grams:g} g. Check the serving size.")
    if row["saturated_fat_g"] is not None and row["saturated_fat_g"] > (row["fat_g"] or 0) + 0.5:
        raise FixError("Saturated fat can't be more than total fat.")
    for key, label in (("fiber_g", "Fiber"), ("sugars_g", "Sugars")):
        if row[key] is not None and row[key] > (row["carbs_g"] or 0) + 1:
            raise FixError(f"{label} can't be more than total carbohydrate.")
    for key, label in (("sodium_mg", "Sodium"), ("cholesterol_mg", "Cholesterol")):
        if row[key] is not None and row[key] > grams * 1000:
            raise FixError(f"{label} is in milligrams: {row[key]:g} mg is more than the serving weighs.")


def whole_number(value, problem):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise FixError(problem) from None


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
