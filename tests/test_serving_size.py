"""How big a serving is (helpers/serving_size.py). The nutrition page's
part is in test_nutrition.py."""
import pytest

from helpers import serving_size


def line(text, grams, food, counted=True):
    """One line of a nutrition estimate, as nutrition.estimate gives it."""
    return {"text": text, "grams": grams, "food": food, "counted": counted}


def estimate(*lines, not_counted=0):
    return {"lines": list(lines), "not_counted": [{}] * not_counted}


@pytest.mark.parametrize("food, factor", [
    ("Pasta, dry, enriched", 2.25),
    ("Noodles, egg, dry, unenriched", 2.25),
    ("Rice noodles, dry", 2.25),
    ("Rice, white, long-grain, regular, raw, enriched", 2.6),
    ("Rice, white, glutinous, unenriched, uncooked", 2.6),
    ("Wild rice, raw", 3.5),
    ("Rice, white, long-grain, precooked or instant, enriched, dry", 3.5),
    ("Rice, white, long-grain, precooked or instant, enriched, prepared", None),
    ("Pasta, cooked", None),                       # already cooked
    ("Rice, cooked, NFS", None),
    ("Macaroni or noodles with cheese", None),     # a dish, not a dry grain
    ("Potatoes, red, without skin, raw", None),    # raw, but not a grain
    ("Flour, rice, white", None),
    (None, None),
])
def test_cooked_factor(food, factor):
    assert serving_size.cooked_factor(food) == factor


def test_weight_of_a_salad():
    recipe = {"recipeCategory": "Salads", "recipeInstruction": ["Boil the potatoes.", "Mix."]}
    weight = serving_size.whole_recipe(recipe, estimate(
        line("8 red potatoes", 1704, "Potatoes, red, without skin, raw"),
        line("1 1/2 cup mayonnaise", 330, "Mayonnaise, regular"),
        line("salt, to taste", None, None, counted=False)))
    assert weight == {"grams": 2034, "cooked": [], "missing": 0, "cooking": None, "loss": 0,
                      "grams_per_cup": serving_size.GRAMS_PER_CUP["salads"]}


def test_dry_pasta_counts_cooked():
    recipe = {"recipeCategory": "Main Dishes", "recipeInstruction": "Bake at 350 for 30 minutes."}
    weight = serving_size.whole_recipe(recipe, estimate(
        line("1 lb spaghetti", 454, "Pasta, dry, enriched"),
        line("1 jar spaghetti sauce", 680, "Spaghetti sauce"),
        line("1 whole chicken", None, "Chicken, whole, raw", counted=False),
        not_counted=1))
    assert weight["grams"] == pytest.approx((454 * 2.25 + 680) * 0.9)     # 10% dried out in the oven
    assert weight["cooked"] == [("1 lb spaghetti", 2.25)]
    assert weight["missing"] == 1
    assert weight["cooking"] == "baked"
    assert weight["grams_per_cup"] is None       # main dishes aren't measured in cups


def test_nothing_weighed():
    recipe = {"recipeCategory": "Soups"}
    assert serving_size.whole_recipe(recipe, estimate()) is None
    assert serving_size.whole_recipe(recipe, estimate(line("1 whole chicken", None, None, counted=False))) is None


@pytest.mark.parametrize("directions, method, loss", [
    (["Preheat the oven to 350."], "baked", 0.10),
    (["Bake 20 minutes."], "baked", 0.10),
    ("Baking time is short.", "baked", 0.10),
    (["Simmer gently."], "simmered", 0.05),
    (["Put everything in the crock pot.", "Cook on low 8 hours."], "simmered", 0.05),
    (["Cook on low in a slow cooker."], "simmered", 0.05),
    (["Simmer the sauce.", "Pour over the noodles and bake."], "baked", 0.10),    # baked wins
    (["Boil the potatoes.", "Mix."], None, 0),
    (None, None, 0),
])
def test_cooking(directions, method, loss):
    assert serving_size.cooking({"recipeInstruction": directions}) == (method, loss)


def test_simmered_soup_loses_less():
    recipe = {"recipeCategory": "Soups", "recipeInstruction": ["Simmer 2 hours."]}
    weight = serving_size.whole_recipe(recipe, estimate(line("8 cups broth", 2000, "Soup, chicken broth")))
    assert weight["grams"] == pytest.approx(1900)
    assert weight["cooking"] == "simmered"


@pytest.mark.parametrize("grams, text", [
    (0.2, "1 g"), (7.4, "7 g"), (62.5, "65 g"), (251, "250 g"), (255, "260 g"), (2507, "2,510 g"),
])
def test_grams_text(grams, text):
    assert serving_size.grams_text(grams) == text


@pytest.mark.parametrize("cups, text", [
    (0.01, "1 tbsp"), (0.1, "2 tbsp"), (0.125, "\u00bc cup"), (0.25, "\u00bc cup"), (0.5, "\u00bd cup"), (1.1, "1 cup"),
    (1.5, "1 \u00bd cups"), (1.8, "1 \u00be cups"), (10, "10 cups"),
])
def test_cups_text(cups, text):
    assert serving_size.cups_text(cups) == text


def test_size_text():
    salad = {"grams": 2507, "grams_per_cup": 225}
    assert serving_size.size_text(salad, 10) == "About 250 g, roughly 1 cup"
    assert serving_size.size_text(salad, 1) == "About 2,510 g, roughly 11 \u00bc cups"
    cake = {"grams": 1200, "grams_per_cup": None}
    assert serving_size.size_text(cake, 12) == "About 100 g"


def test_category_cups():
    assert serving_size.grams_per_cup({"recipeCategory": " Soups "}) == serving_size.GRAMS_PER_CUP["soups"]
    assert serving_size.grams_per_cup({"recipeCategory": ["Dips And Spreads"]}) is not None
    assert serving_size.grams_per_cup({"recipeCategory": "Desserts"}) is None
    assert serving_size.grams_per_cup({}) is None
