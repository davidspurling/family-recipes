"""The nutrition estimate (helpers/nutrition.py) and the Servings box
(helpers/servings.py)."""
import sqlite3

import pytest

import config
from conftest import ALICE, CAKE, SOUP, flashes, get_recipe, login_as
from helpers import nutrition, servings

# The page needs recipe-nutrition and ingredient-parser-nlp; the server may not have them yet
try:
    import recipe_nutrition  # noqa: F401
    from recipe_nutrition.overrides import Overrides
    from recipe_nutrition.usda_import import SCHEMA
    HAVE_PACKAGE = True
except ImportError:
    HAVE_PACKAGE = False
needs_nutrition = pytest.mark.skipif(not HAVE_PACKAGE, reason="recipe-nutrition not installed")

# A tiny made-up USDA file, with the FDC IDs ingredient-parser-nlp gives
# the test recipes' lines: fdc_id, data type, description
FLOUR, COCOA, CHICKEN, CARROTS = 174273, 2705587, 171116, 170393
FOODS = [
    (FLOUR, "sr_legacy_food", "Flour, wheat, all-purpose"),
    (COCOA, "sr_legacy_food", "Cocoa, dry powder, unsweetened"),
    (CHICKEN, "sr_legacy_food", "Chicken, whole, raw"),
    (CARROTS, "sr_legacy_food", "Carrots, raw"),
]
NUTRIENTS = [(1008, "Energy", "KCAL"), (1003, "Protein", "G"), (1004, "Total lipid (fat)", "G"),
             (1005, "Carbohydrate, by difference", "G"), (1093, "Sodium, Na", "MG")]
# Per 100 g
FOOD_NUTRIENTS = [
    (FLOUR, 1008, 364), (FLOUR, 1003, 10), (FLOUR, 1004, 1), (FLOUR, 1005, 76), (FLOUR, 1093, 2),
    (COCOA, 1008, 228), (COCOA, 1003, 20), (COCOA, 1004, 14), (COCOA, 1005, 58), (COCOA, 1093, 21),
    (CHICKEN, 1008, 215), (CHICKEN, 1003, 19), (CHICKEN, 1004, 15), (CHICKEN, 1005, 0), (CHICKEN, 1093, 70),
    (CARROTS, 1008, 41), (CARROTS, 1003, 1), (CARROTS, 1004, 0.2), (CARROTS, 1005, 10), (CARROTS, 1093, 69),
]
# fdc_id, amount, unit, description, modifier, grams
PORTIONS = [
    (FLOUR, 1.0, "undetermined", None, "cup", 125.0),
    (CARROTS, 1.0, "undetermined", None, "medium", 61.0),
]


@pytest.fixture
def usda_file(tmp_path, monkeypatch):
    path = tmp_path / "fdc.sqlite"
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO food VALUES (?, ?, ?, 'test')", FOODS)
    con.executemany("INSERT INTO nutrient VALUES (?, ?, ?)", NUTRIENTS)
    con.executemany("INSERT INTO food_nutrient VALUES (?, ?, ?)", FOOD_NUTRIENTS)
    con.executemany("INSERT INTO portion VALUES (?, ?, ?, ?, ?, ?)", PORTIONS)
    con.commit()
    con.close()
    monkeypatch.setattr(config, "NUTRITION_DB", str(path))
    # The package's own fixes name real USDA foods this file doesn't have
    monkeypatch.setattr(nutrition, "_default_overrides", Overrides())
    return path


@pytest.fixture
def no_usda_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "NUTRITION_DB", str(tmp_path / "missing.sqlite"))


def page(client, recipe_id=CAKE):
    return client.get(f"/nutrition?recipe_id={recipe_id}").data.decode()


# ---------------------------------------------------------------- servings
def test_servings_from_the_form():
    assert servings.from_form("8") == ("8", None)
    assert servings.from_form(" 1.50 ") == ("1.5", None)
    assert servings.from_form("") == ("", None)
    assert servings.from_form(None) == ("", None)
    for bad in ("0", "-2", "eight", "1e9", "nan"):
        assert servings.from_form(bad) == (None, servings.PROBLEM), bad


def test_servings_as_a_number():
    assert servings.number("4") == 4
    assert servings.number("") is None
    assert servings.number("2 loaves") is None       # an imported recipe's text


def test_editor_saves_servings(client, db):
    login_as(client, ALICE)
    form = {"uuid": CAKE, "category": "Desserts", "recipe_name": "Chocolate Cake",
            "ingred[]": ["2 cups flour", "1 cup cocoa powder"],
            "directions[]": ["Mix everything.", "Bake for 30 minutes."]}
    client.post("/save_recipe", data=dict(form, servings="12"))
    assert get_recipe(db, CAKE)["recipeYield"] == "12"
    assert 'value="12"' in client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode()

    client.post("/save_recipe", data=dict(form, servings=""))
    assert get_recipe(db, CAKE)["recipeYield"] == ""


def test_editor_refuses_bad_servings(client, db):
    login_as(client, ALICE)
    response = client.post("/save_recipe", data={
        "uuid": CAKE, "category": "Desserts", "recipe_name": "Chocolate Cake v2",
        "ingred[]": ["2 cups flour"], "directions[]": ["Mix."], "servings": "lots"})
    assert servings.PROBLEM in response.data.decode().replace("&#39;", "'")
    assert get_recipe(db, CAKE)["name"] == "Chocolate Cake"       # nothing saved


# ---------------------------------------------------------------- when it shows
def test_no_button_without_the_usda_file(client, no_usda_file):
    assert not nutrition.available()
    assert "fa-apple-whole" not in client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    response = client.get(f"/nutrition?recipe_id={CAKE}")
    assert response.status_code == 302


@needs_nutrition
def test_button_on_food_recipes_only(client, db, usda_file):
    assert nutrition.available()
    assert "fa-apple-whole" in client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.recipeCategory', 'Household Stuff') "
               "WHERE recipe_id = ?", (SOUP,))
    db.commit()
    assert "fa-apple-whole" not in client.get(f"/view_recipe?recipe_id={SOUP}").data.decode()
    assert client.get(f"/nutrition?recipe_id={SOUP}").status_code == 302


@needs_nutrition
def test_site_setting_turns_it_off(client, db, usda_file):
    db.execute("INSERT OR REPLACE INTO site_settings_tbl VALUES ('nutrition_on', 'false')")
    db.commit()
    assert "fa-apple-whole" not in client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert client.get(f"/nutrition?recipe_id={CAKE}").status_code == 302


def test_unknown_recipe(client, no_usda_file):
    assert client.get("/nutrition?recipe_id=nope").status_code == 302
    assert "Recipe not found" in flashes(client)


# ---------------------------------------------------------------- the estimate
@needs_nutrition
def test_estimate_counts_what_it_can(client, db, usda_file):
    con = sqlite3.connect(config.DB_PATH)
    result = nutrition.estimate(get_recipe(db, SOUP), con)
    con.close()
    lines = {line["text"]: line for line in result["lines"]}
    # 2 medium carrots = 122 g at 41 kcal / 100 g
    assert lines["2 carrots"]["counted"]
    assert lines["2 carrots"]["grams"] == pytest.approx(122)
    # "1 whole chicken": a match, but no weight for one chicken
    chicken = lines["1 whole chicken"]
    assert not chicken["counted"]
    assert chicken["fdc_id"] == CHICKEN and chicken["weight_unit"] == "count"
    assert result["totals"]["energy_kcal"] == pytest.approx(122 * 0.41)
    assert result["not_counted"] == [chicken]


@needs_nutrition
def test_page_for_visitors(client, usda_file):
    text = page(client)
    assert "Nutrition estimate" in text
    assert "whole-recipe totals" in text
    assert "Calories" in text and "Sodium" in text
    assert "2 cups flour" in text
    assert "Set weight" not in text and "data-change" not in text       # visitors can't fix
    assert "logged in can fix" in text
    assert "How to fix a line" not in text


@needs_nutrition
def test_page_uses_stored_servings(client, db, usda_file):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.recipeYield', '4') "
               "WHERE recipe_id = ?", (CAKE,))
    db.commit()
    text = page(client)
    assert 'value="4"' in text
    assert "The recipe says 4" in text


# ---------------------------------------------------------------- fixes
@needs_nutrition
def test_logged_in_can_search_and_change_a_food(client, db, usda_file):
    assert client.get("/nutrition/search?q=flour").status_code == 302      # login needed
    login_as(client, ALICE)
    text = page(client)
    assert "data-change" in text
    assert "How to fix a line" in text
    assert f"/edit_recipe?recipe_id={CAKE}" in text          # Alice wrote the cake
    assert f"/edit_recipe?recipe_id={SOUP}" not in page(client, SOUP)    # Bob's soup: no edit link for her
    found = client.get("/nutrition/search?q=Cocoa+powder").get_json()
    assert found == {"all_words": True,
                     "foods": [{"fdc_id": COCOA, "description": "Cocoa, dry powder, unsweetened", "kcal": 228}]}

    response = client.post("/nutrition/fix_food",
                           data={"recipe_id": CAKE, "name": "Cocoa Powder", "fdc_id": str(FLOUR)})
    assert response.status_code == 302 and "#lines" in response.location
    assert db.execute("SELECT fdc_id, changed_by FROM nutrition_food_tbl WHERE name = 'cocoa powder'").fetchone() \
        == (FLOUR, ALICE)
    assert 'Every recipe now counts "cocoa powder" as Flour, wheat, all-purpose' in flashes(client)


@needs_nutrition
def test_a_fix_whose_food_is_gone_spoils_only_its_line(client, db, usda_file):
    db.execute("INSERT INTO nutrition_food_tbl (name, fdc_id) VALUES ('cocoa powder', 999)")
    db.commit()
    con = sqlite3.connect(config.DB_PATH)
    result = nutrition.estimate(get_recipe(db, CAKE), con)
    con.close()
    assert [line["text"] for line in result["not_counted"]] == ["1 cup cocoa powder"]
    assert "999" in result["not_counted"][0]["reason"]


@needs_nutrition
def test_set_weight_counts_the_line(client, db, usda_file):
    login_as(client, ALICE)
    assert "Set weight" in page(client, SOUP)
    client.post("/nutrition/fix_size",
                data={"recipe_id": SOUP, "fdc_id": str(CHICKEN), "unit": "count", "grams": "1400"})
    con = sqlite3.connect(config.DB_PATH)
    result = nutrition.estimate(get_recipe(db, SOUP), con)
    con.close()
    assert result["not_counted"] == []
    assert result["totals"]["energy_kcal"] == pytest.approx(1400 * 2.15 + 122 * 0.41)


@needs_nutrition
@pytest.mark.parametrize("url, data", [
    ("/nutrition/fix_food", {"name": "flour", "fdc_id": "999"}),        # not in the USDA file
    ("/nutrition/fix_food", {"name": "", "fdc_id": str(FLOUR)}),
    ("/nutrition/fix_size", {"fdc_id": str(FLOUR), "unit": "cup", "grams": "0"}),
    ("/nutrition/fix_size", {"fdc_id": str(FLOUR), "unit": "", "grams": "100"}),
    ("/nutrition/fix_size", {"fdc_id": "x", "unit": "cup", "grams": "100"}),
])
def test_bad_fixes_are_refused(client, db, usda_file, url, data):
    login_as(client, ALICE)
    client.post(url, data=dict(data, recipe_id=CAKE))
    assert db.execute("SELECT COUNT(*) FROM nutrition_food_tbl").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM nutrition_size_tbl").fetchone()[0] == 0


@needs_nutrition
def test_fixes_need_login_and_csrf(client, db, usda_file):
    client.post("/nutrition/fix_food", data={"recipe_id": CAKE, "name": "flour", "fdc_id": str(FLOUR)})
    login_as(client, ALICE)
    client.post("/nutrition/fix_food", data={"recipe_id": CAKE, "name": "flour", "fdc_id": str(FLOUR),
                                              "csrf_token": "wrong"})
    assert db.execute("SELECT COUNT(*) FROM nutrition_food_tbl").fetchone()[0] == 0


@needs_nutrition
def test_search_tries_fewer_words(usda_file):
    # No food has "dutch", so the foods with the other words
    found = nutrition.search("dutch cocoa powder")
    assert found["all_words"] is False
    assert [food["fdc_id"] for food in found["foods"]] == [COCOA]
    # "whole" in chicken, "raw" in chicken and carrots: the pair first, then each word
    found = nutrition.search("whole raw")
    assert found["all_words"] is True
    assert [food["fdc_id"] for food in found["foods"]] == [CHICKEN]
    # The last word is usually the food: "whole" alone would find chicken first
    assert [food["fdc_id"] for food in nutrition.search("whole carrots")["foods"]] == [CARROTS, CHICKEN]
    assert nutrition.search("caviar") == {"all_words": True, "foods": []}
    assert nutrition.search("") == {"all_words": True, "foods": []}
