"""
How big a serving is: the recipe's weight divided by the servings, on the
nutrition page ("About 250 g, roughly 1 cup").

The weight is the sum of the ingredient lines the nutrition estimate could
weigh (helpers/nutrition.py), as written: raw. Two corrections make it
closer to the finished dish:

- Dry pasta, noodles and rice are counted at their cooked weight, because
  they take up water that isn't an ingredient line.
- Water that cooks off is taken off: a share for baked recipes and a
  smaller one for simmered ones (COOKING_LOSS), found from the directions.
  These are typical amounts, so the page says it is an estimate.

Cups are only shown for scoopable categories (soups, salads, sides, dips),
using a typical weight of a cup for the category. Other foods are served
by count (a slice, a cookie), which the weight can't tell.
"""
import math
import re

# Dry grain foods that cook in water that isn't in the recipe: (pattern for
# the USDA food's description, cooked weight / dry weight). Matched only
# when the description says it is dry or raw ("Pasta, cooked" is already
# cooked). From USDA cup weights: 1 cup raw white rice (185 g) makes about
# 3 cups cooked (158 g each).
COOKED_FACTORS = (
    (re.compile(r"^wild rice\b", re.IGNORECASE), 3.5),
    (re.compile(r"^rice noodles\b", re.IGNORECASE), 2.25),
    # 1 cup dry instant rice (95 g) makes 2 cups (165 g each)
    (re.compile(r"^rice\b.*\binstant\b", re.IGNORECASE), 3.5),
    (re.compile(r"^rice\b", re.IGNORECASE), 2.6),
    (re.compile(r"^(pasta|noodles|macaroni|spaghetti)\b", re.IGNORECASE), 2.25),
)
DRY_WORDS = re.compile(r"\b(dry|raw|uncooked)\b", re.IGNORECASE)

# Typical grams in a cup, for categories served by the scoop (lowercase)
GRAMS_PER_CUP = {
    "soups": 245,
    "dips and spreads": 240,
    "salads": 225,
    "side dishes": 200,
}
TABLESPOONS_PER_CUP = 16

# How a recipe is cooked, from words in its directions, in the order
# checked (a casserole simmered and then baked counts as baked):
# (name, pattern, share of the weight lost as water)
COOKING_LOSS = (
    ("baked", re.compile(r"\b(bake[sd]?|baking|oven)\b", re.IGNORECASE), 0.10),
    ("simmered", re.compile(r"\b(simmer(s|ed|ing)?|slow cooker|crock ?pot|crockpot)\b", re.IGNORECASE), 0.05),
)

FRACTIONS = {0: "", 1: "\u00bc", 2: "\u00bd", 3: "\u00be"}


def round_half_up(number):
    """2.5 -> 3, like the page's Math.round (Python's round gives 2)."""
    return math.floor(number + 0.5)


def cooked_factor(food):
    """Cooked weight / dry weight for a USDA food description, or None."""
    food = str(food or "").strip()
    if not DRY_WORDS.search(food):
        return None
    for pattern, factor in COOKED_FACTORS:
        if pattern.search(food):
            return factor
    return None


def cooking(recipe):
    """(name, share lost) for how the directions cook the recipe, from
    COOKING_LOSS, or (None, 0) when nothing is lost."""
    directions = recipe.get("recipeInstruction")
    if isinstance(directions, str):
        directions = [directions]
    text = " ".join(str(step or "") for step in directions or [])
    for name, pattern, loss in COOKING_LOSS:
        if pattern.search(text):
            return name, loss
    return None, 0


def grams_per_cup(recipe):
    """The category's typical grams in a cup, or None if it isn't scooped."""
    category = recipe.get("recipeCategory")
    if isinstance(category, list):
        category = category[0] if category else ""
    return GRAMS_PER_CUP.get(str(category or "").strip().lower())


def whole_recipe(recipe, result):
    """The recipe's weight from a nutrition estimate (nutrition.estimate's
    result), or None when no line could be weighed.

    Returns {"grams": total, dry pasta and rice counted cooked and water
    that cooks off taken off; "cooked": [(line text, factor), ...];
    "missing": lines not counted; "cooking": "baked", "simmered" or None;
    "loss": the share taken off (0.1 is 10%); "grams_per_cup": float or
    None}.
    """
    total = 0.0
    cooked = []
    for line in result["lines"]:
        if not line["counted"] or not line["grams"]:
            continue
        factor = cooked_factor(line["food"])
        if factor is None:
            total += line["grams"]
        else:
            total += line["grams"] * factor
            cooked.append((line["text"], factor))
    if total <= 0:
        return None
    method, loss = cooking(recipe)
    return {"grams": total * (1 - loss), "cooked": cooked, "missing": len(result["not_counted"]),
            "cooking": method, "loss": loss, "grams_per_cup": grams_per_cup(recipe)}


def grams_text(grams):
    """Rounded the way a person would say it: 7 g, 35 g, 250 g, 2,510 g."""
    if grams < 10:
        rounded = max(1, round_half_up(grams))
    elif grams < 100:
        rounded = 5 * round_half_up(grams / 5)
    else:
        rounded = 10 * round_half_up(grams / 10)
    return f"{rounded:,} g"


def cups_text(cups):
    """To the nearest quarter cup ("1 \u00bd cups"); below a quarter cup in
    tablespoons ("2 tbsp")."""
    quarters = round_half_up(cups * 4)
    if quarters < 1:
        tablespoons = max(1, round_half_up(cups * TABLESPOONS_PER_CUP))
        return f"{tablespoons} tbsp"
    whole, part = divmod(quarters, 4)
    if whole == 0:
        amount = FRACTIONS[part]
    elif part == 0:
        amount = str(whole)
    else:
        amount = f"{whole} {FRACTIONS[part]}"
    if quarters <= 4:
        return f"{amount} cup"
    return f"{amount} cups"


def size_text(weight, servings):
    """"About 250 g, roughly 1 cup" for one serving (whole_recipe's result
    divided by servings)."""
    grams = weight["grams"] / servings
    text = f"About {grams_text(grams)}"
    if weight["grams_per_cup"]:
        text += f", roughly {cups_text(grams / weight['grams_per_cup'])}"
    return text
