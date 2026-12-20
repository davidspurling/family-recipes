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
def test_no_amount_and_supplies_are_not_measured(client, db, usda_file):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.recipeIngredient', "
               "json('[\"2 carrots\", \"salt (and pepper), to taste\", \"1 sheet parchment paper\", "
               "\"1 whole chicken\"]')) WHERE recipe_id = ?", (SOUP,))
    db.commit()
    con = sqlite3.connect(config.DB_PATH)
    result = nutrition.estimate(get_recipe(db, SOUP), con)
    con.close()
    assert [line["text"] for line in result["not_measured"]] == ["salt (and pepper), to taste",
                                                               "1 sheet parchment paper"]
    assert [line["reason"] for line in result["not_measured"]] == [nutrition.NO_AMOUNT, nutrition.NOT_FOOD]
    assert [line["text"] for line in result["not_counted"]] == ["1 whole chicken"]
    login_as(client, ALICE)
    text = page(client, SOUP)
    assert "1 of 2 lines not counted" in text
    assert "Not measured (no amount, or not a food)" in text
    assert "Not measured: not a food" in text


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


# ---------------------------------------------------------------- Add from label
# A made-up label: 1 tbsp (5 g) of a cocoa mix
LABEL = {"food_name": "Test Cocoa Mix", "serving": "1 tbsp", "serving_grams": "5", "calories": "20",
         "fat_g": "0.5", "saturated_fat_g": "0", "cholesterol_mg": "", "sodium_mg": "10mg", "carbs_g": "3",
         "fiber_g": "1", "sugars_g": "2", "protein_g": "1"}


def save_label(client, name="cocoa powder", recipe_id=CAKE, **changes):
    return client.post("/nutrition/fix_label", data=dict(LABEL, recipe_id=recipe_id, name=name, **changes))


def label_count(db):
    return db.execute("SELECT COUNT(*) FROM nutrition_label_tbl").fetchone()[0]


@pytest.fixture
def activity(caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    return lambda: [r.getMessage() for r in caplog.records if r.name == "recipe_activity"]


@needs_nutrition
def test_add_from_label_counts_the_line(client, db, usda_file, activity):
    login_as(client, ALICE)
    assert "Add from label" in page(client)
    response = save_label(client, name="Cocoa Powder")
    assert response.status_code == 302 and "#lines" in response.location
    assert 'Every recipe now counts "cocoa powder" as Test Cocoa Mix, from its label' in flashes(client)
    row = db.execute("SELECT food_name, serving, serving_grams, calories, sodium_mg, cholesterol_mg, changed_by "
                     "FROM nutrition_label_tbl WHERE name = 'cocoa powder'").fetchone()
    assert row == ("Test Cocoa Mix", "1 tbsp", 5, 20, 10, None, ALICE)
    assert activity() == [f'NUTRITION by {ALICE} - "cocoa powder" -> label "Test Cocoa Mix" (1 tbsp = 5 g, 20 cal)']

    con = sqlite3.connect(config.DB_PATH)
    result = nutrition.estimate(get_recipe(db, CAKE), con)
    con.close()
    cocoa = {line["text"]: line for line in result["lines"]}["1 cup cocoa powder"]
    # 1 cup = 16 tbsp of 5 g, at 20 cal a tbsp
    assert cocoa["counted"] and cocoa["label"] and cocoa["food"] == "Test Cocoa Mix"
    assert cocoa["grams"] == pytest.approx(80)
    assert cocoa["kcal"] == pytest.approx(320)
    text = page(client)
    assert "Edit label" in text and "(from its" in text
    assert '"food_name": "Test Cocoa Mix"' in text        # the dialog is filled in from the saved label


@needs_nutrition
def test_label_and_usda_food_replace_each_other(client, db, usda_file):
    login_as(client, ALICE)
    client.post("/nutrition/fix_food", data={"recipe_id": CAKE, "name": "cocoa powder", "fdc_id": str(COCOA)})
    save_label(client)
    assert db.execute("SELECT COUNT(*) FROM nutrition_food_tbl").fetchone()[0] == 0
    assert label_count(db) == 1
    client.post("/nutrition/fix_food", data={"recipe_id": CAKE, "name": "cocoa powder", "fdc_id": str(COCOA)})
    assert label_count(db) == 0


@needs_nutrition
def test_names_sharing_a_label_food_get_the_new_numbers(client, db, usda_file):
    login_as(client, ALICE)
    save_label(client, name="cocoa powder")
    save_label(client, name="cocoa mix", food_name="test cocoa mix", calories="25")
    calories = db.execute("SELECT name, calories FROM nutrition_label_tbl ORDER BY name").fetchall()
    assert calories == [("cocoa mix", 25), ("cocoa powder", 25)]


@needs_nutrition
@pytest.mark.parametrize("changes, message", [
    ({"name": ""}, "The name is missing"),
    ({"food_name": "  "}, "Give the food a name"),
    ({"serving_grams": ""}, "Serving size in grams is missing"),
    ({"serving_grams": "0"}, "Serving size must be more than 0"),
    ({"calories": ""}, "Calories are missing"),
    ({"fat_g": "lots"}, "Total fat must be a number"),
    ({"protein_g": "-1"}, "Protein must be 0 or more"),
    ({"carbs_g": "nan"}, "Total carbohydrate must be 0 or more"),
    ({"carbs_g": "30"}, "add up to 31.5 g, more than the 5 g serving"),
    ({"calories": "200"}, "200 calories is too many for 5 g"),
    ({"saturated_fat_g": "2"}, "Saturated fat can't be more than total fat"),
    ({"sugars_g": "5"}, "Sugars can't be more than total carbohydrate"),
    ({"sodium_mg": "9000"}, "Sodium is in milligrams"),
    ({"serving": "2"}, "The serving '2' needs a unit"),
])
def test_bad_labels_are_refused(client, db, usda_file, changes, message):
    login_as(client, ALICE)
    name = changes.pop("name", "cocoa powder")
    save_label(client, name=name, **changes)
    assert message in " ".join(flashes(client))
    assert label_count(db) == 0


@needs_nutrition
def test_label_fix_needs_login_and_csrf(client, db, usda_file):
    save_label(client)
    login_as(client, ALICE)
    save_label(client, csrf_token="wrong")
    assert label_count(db) == 0
    assert "Add from label" not in page(client.application.test_client())      # visitors can't fix


# ---------------------------------------------------------------- serving size
@needs_nutrition
def test_page_shows_serving_size(client, db, usda_file):
    # Soup: 2 carrots = 122 g, less 5% simmered off = 116 g; the chicken isn't counted
    text = page(client, SOUP)
    assert "Whole recipe:" in text
    assert "About 120 g, roughly \u00bd cup" in text
    assert "1 line not\n" in text or "1 line not " in text
    assert "Cups assume about 245 g a cup" in text
    assert "About 5% taken off for water that" in text and "simmering cooks off" in text

    # Cake: 2 cups flour = 250 g, less 10% baked = 225 g, in 4; cocoa has no weight; no cups for desserts
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.recipeYield', '4') "
               "WHERE recipe_id = ?", (CAKE,))
    db.commit()
    text = page(client)
    assert "Serving\n" in text or "Serving size:" in text
    assert "About 55 g<" in text
    assert "About 10% taken off" in text and "baking dries out" in text
    assert "Cups assume" not in text


@needs_nutrition
def test_no_serving_size_when_nothing_is_weighed(client, db, usda_file):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.recipeIngredient', "
               "json('[\"1 whole chicken\"]')) WHERE recipe_id = ?", (SOUP,))
    db.commit()
    assert 'id="size-text"' not in page(client, SOUP)
