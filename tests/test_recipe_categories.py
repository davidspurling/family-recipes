"""
Recipe categories in the database: the starting list, the admin Recipe
Categories page (add, rename/merge, reorder, remove), the edit and import
forms only offering listed categories, and the history trigger ignoring a
change to the category alone.
"""
import html
import json
import sqlite3

import pytest

import app as app_module
import config
from helpers import categories, cookbook, db_setup
from conftest import ADMIN, ALICE, BREAD, CAKE, SOUP, flashes, get_recipe, login_as

USUAL = list(config.STARTING_CATEGORIES)


def listed_in(path):
    """The category list in the database at path."""
    con = sqlite3.connect(path)
    try:
        return categories.names(con)
    finally:
        con.close()


def history_count(db, recipe_id=CAKE):
    return db.execute("SELECT COUNT(*) FROM recipe_history_tbl WHERE recipe_id = ?", (recipe_id,)).fetchone()[0]


def set_category(db, recipe_id, name):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.recipeCategory', ?) WHERE recipe_id = ?",
               (name, recipe_id))
    db.commit()


# ------------------------------------------------------------ the starting list
def test_new_database_gets_the_usual_categories(tmp_path):
    path = str(tmp_path / "new.db")
    db_setup.init_db(path)
    assert listed_in(path) == USUAL


def test_older_database_keeps_the_categories_its_recipes_use(tmp_path):
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE recipe_tbl(recipe_id TEXT NOT NULL, recipe_json TEXT NOT NULL, PRIMARY KEY (recipe_id))")
    for rid, cat in [("a", "Dessert"), ("b", "desserts"), ("c", "Soups"), ("d", ""), ("e", None)]:
        con.execute("INSERT INTO recipe_tbl VALUES (?, ?)", (rid, json.dumps({"recipeCategory": cat})))
    con.execute("INSERT INTO recipe_tbl VALUES ('f', 'not json')")
    con.commit()
    con.close()
    db_setup.init_db(path)
    assert listed_in(path) == USUAL + ["Dessert"]     # "desserts" is Desserts already


def test_starting_list_skips_repeats(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STARTING_CATEGORIES", ["Cakes", "Pies", "cakes"])
    path = str(tmp_path / "new.db")
    db_setup.init_db(path)
    assert listed_in(path) == ["Cakes", "Pies"]


def test_removed_categories_dont_come_back(db_path, db):
    categories.remove(db, "Spice Mixes")
    db_setup.init_db(db_path)                                 # the site restarting
    assert "Spice Mixes" not in categories.names(db)


# ------------------------------------------------------------ the history trigger (option B)
def test_category_only_change_adds_no_history(db):
    set_category(db, CAKE, "Soups")
    assert history_count(db) == 0


def test_any_other_change_still_adds_history(db):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.name', 'X', '$.recipeCategory', 'Soups') "
               "WHERE recipe_id = ?", (CAKE,))
    db.commit()
    assert history_count(db) == 1


def test_changing_only_the_category_on_the_edit_page_is_still_history(client, db):
    login_as(client, ALICE)
    recipe = get_recipe(db, CAKE)
    client.post("/save_recipe", data={"uuid": CAKE, "category": "Soups", "recipe_name": recipe["name"],
                                      "ingred[]": recipe["recipeIngredient"],
                                      "directions[]": recipe["recipeInstruction"]})
    assert get_recipe(db, CAKE)["recipeCategory"] == "Soups"
    assert history_count(db) == 1                            # dateModified changed too


def test_broken_json_still_gets_history(db):
    db.execute("INSERT INTO recipe_tbl VALUES ('broken', 'not json')")
    db.execute("UPDATE recipe_tbl SET recipe_json = 'still not json' WHERE recipe_id = 'broken'")
    db.commit()
    assert history_count(db, "broken") == 1


# ------------------------------------------------------------ edit and import forms
def test_edit_form_offers_the_list_in_order(client, db_path, db):
    categories.move(db, "Soups", -1)
    login_as(client, ALICE)
    page = client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode()
    assert page.index("<option value='Soups'") < page.index("<option value='Side Dishes'")
    assert "<option value='Desserts' selected>" in page


def test_edit_form_matches_category_ignoring_capitals(client, db):
    set_category(db, CAKE, "desserts")
    login_as(client, ALICE)
    page = client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode()
    assert "<option value='Desserts' selected>" in page and "isn't one of this site's" not in page


@pytest.fixture
def imported(monkeypatch, public_dns):
    def fake(category):
        recipe = {"uuid": "imported-1", "name": "Lemon Tart", "recipeCategory": category, "author": ALICE,
                  "recipeIngredient": ["lemons"], "recipeInstruction": ["Bake."]}
        monkeypatch.setattr(app_module, "scrape_url", lambda url, author: recipe)
    return fake


def test_import_with_an_unknown_category_must_pick_one(client, imported):
    imported("Tarts & Pies")
    login_as(client, ALICE)
    page = html.unescape(client.post("/import_recipe", data={"recipe_url": "https://example.com/tart"}).data.decode())
    assert "This recipe's category, “Tarts & Pies”, isn't one of this site's - pick one of yours." in page
    select = page.split('<select name="category"')[1].split("</select>")[0]
    assert " selected>" not in select and "required" in select


def test_import_with_a_known_category_is_chosen(client, imported):
    imported("DESSERTS")
    login_as(client, ALICE)
    page = client.post("/import_recipe", data={"recipe_url": "https://example.com/tart"}).data.decode()
    assert "<option value='Desserts' selected>" in page and "isn't one of this site's" not in page


def test_saving_an_unlisted_category_is_refused_keeping_the_typing(client, db):
    login_as(client, ALICE)
    response = client.post("/save_recipe", data={"uuid": "new-one", "category": "Tarts", "recipe_name": "Lemon Tart",
                                                 "ingred[]": ["lemons"], "directions[]": ["Bake."], "story": "Gran's"})
    text = html.unescape(response.data.decode())
    assert response.status_code == 200
    assert "\"Tarts\" isn't one of the site's categories any more - pick another" in text
    assert 'value = "Lemon Tart"' in text and "lemons" in text and "Gran's" in text
    assert get_recipe(db, "new-one") is None


def test_saved_category_uses_the_lists_spelling(client, db):
    login_as(client, ALICE)
    client.post("/save_recipe", data={"uuid": "new-two", "category": "salads", "recipe_name": "Slaw",
                                      "ingred[]": ["cabbage"], "directions[]": ["Chop."]})
    assert get_recipe(db, "new-two")["recipeCategory"] == "Salads"


def test_category_pages_ignore_capitals(client, db):
    set_category(db, CAKE, "desserts")
    assert "Chocolate Cake" in client.get("/list_recipes?category=Desserts").data.decode()


def test_recipes_menu_follows_the_list(client, db_path, db):
    categories.add(db, "Zzz Tarts")
    categories.move(db, "Zzz Tarts", -1)
    page = client.get("/").data.decode()
    assert page.index("Zzz Tarts") < page.index("Spice Mixes")


# ------------------------------------------------------------ the admin page
def act(client, **data):
    return client.post("/recipe_categories", data=data)


@pytest.fixture
def admin(client):
    login_as(client, ADMIN)
    return client


def page(client):
    with client.session_transaction() as s:
        s.pop("_flashes", None)
    return html.unescape(client.get("/recipe_categories").data.decode())


def test_logged_out_and_non_admins_refused(client, db_path, db):
    assert client.get("/recipe_categories").location.endswith("/login")
    login_as(client, ALICE)
    assert client.get("/recipe_categories").location.endswith("/")
    act(client, action="add", new_name="Hacked")
    assert "Must be an admin to manage recipe categories" in flashes(client)
    assert "Hacked" not in categories.names(db)


def test_menu_link_for_admins_only(client):
    login_as(client, ALICE)
    assert "Recipe Categories" not in client.get("/").data.decode()
    login_as(client, ADMIN)
    assert "Recipe Categories" in client.get("/").data.decode()


def test_page_lists_categories_with_recipe_counts(admin):
    text = page(admin)
    assert text.index("Appetizers") < text.index("Spice Mixes")
    assert 'href="/list_recipes?category=Desserts">1</a>' in text
    assert "Not on the list" not in text


def test_add(admin, db_path, caplog, db):
    caplog.set_level("INFO", logger="recipe_activity")
    act(admin, action="add", new_name="  Tarts   And Pies ")
    assert "Added Tarts And Pies" in flashes(admin)
    assert categories.names(db)[-1] == "Tarts And Pies"
    assert any(r.getMessage() == f'CATEGORY by {ADMIN} - added "Tarts And Pies"' for r in caplog.records)


@pytest.mark.parametrize("data, message", [
    ({"action": "add", "new_name": "desserts"}, "There's already a category called Desserts"),
    ({"action": "add", "new_name": "  "}, "Enter a category name"),
    ({"action": "add", "new_name": "x" * 41}, "40 characters or fewer"),
    ({"action": "rename", "name": "Desserts", "new_name": ""}, "Enter a category name"),
    ({"action": "rename", "name": "Nope", "new_name": "Other"}, "That category isn't on the list"),
    ({"action": "remove", "name": "Desserts"}, "Choose where Desserts's 1 recipe should go"),
    ({"action": "remove", "name": "Desserts", "move_to": "Desserts"}, "Choose where Desserts's 1 recipe should go"),
    ({"action": "remove", "name": "Nope"}, "That category isn't on the list"),
    ({"action": "explode"}, "Unknown action"),
])
def test_mistakes_refused(admin, db_path, data, message, db):
    before = categories.names(db)
    act(admin, **data)
    assert any(message in m for m in flashes(admin))
    assert categories.names(db) == before


def test_rename_updates_recipes_without_history(admin, db, db_path, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    act(admin, action="rename", name="Desserts", new_name="Sweets")
    assert "Renamed Desserts to Sweets - 1 recipe updated" in flashes(admin)
    names = categories.names(db)
    assert "Sweets" in names and "Desserts" not in names
    assert names.index("Sweets") == USUAL.index("Desserts")                  # same place in the menu
    assert get_recipe(db, CAKE)["recipeCategory"] == "Sweets"
    assert get_recipe(db, CAKE)["name"] == "Chocolate Cake"                   # nothing else touched
    assert history_count(db) == 0                                            # option B
    assert "Chocolate Cake" in admin.get("/list_recipes?category=Sweets").data.decode()
    assert any('renamed "Desserts" to "Sweets" (1 recipe)' in r.getMessage() for r in caplog.records)


def test_rename_just_the_capitals(admin, db, db_path):
    act(admin, action="rename", name="Desserts", new_name="DESSERTS")
    assert "DESSERTS" in categories.names(db) and "Desserts" not in categories.names(db)
    assert get_recipe(db, CAKE)["recipeCategory"] == "DESSERTS"


def test_rename_onto_another_merges(admin, db, db_path, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    act(admin, action="rename", name="Desserts", new_name="soups")
    assert "Merged Desserts into Soups - 1 recipe moved" in flashes(admin)
    assert "Desserts" not in categories.names(db)
    assert get_recipe(db, CAKE)["recipeCategory"] == "Soups"
    assert get_recipe(db, SOUP)["recipeCategory"] == "Soups"
    assert any('merged "Desserts" into "Soups"' in r.getMessage() for r in caplog.records)


def test_rename_unchanged(admin):
    act(admin, action="rename", name="Desserts", new_name="Desserts")
    assert "Nothing changed" in flashes(admin)


def test_reorder(admin, db_path, db):
    act(admin, action="down", name="Appetizers")
    assert categories.names(db)[:2] == ["Beverages", "Appetizers"]
    act(admin, action="up", name="Appetizers")
    act(admin, action="up", name="Appetizers")                # already first: stays
    assert categories.names(db)[:2] == ["Appetizers", "Beverages"]
    act(admin, action="down", name="Spice Mixes")             # already last: stays
    assert categories.names(db)[-1] == "Spice Mixes"


def test_remove_an_empty_category(admin, db_path, db):
    act(admin, action="remove", name="Spice Mixes")
    assert "Removed Spice Mixes" in flashes(admin)
    assert "Spice Mixes" not in categories.names(db)


def test_remove_moving_its_recipes(admin, db, db_path):
    act(admin, action="remove", name="Desserts", move_to="Breads And Rolls")
    assert "Removed Desserts - 1 recipe moved to Breads And Rolls" in flashes(admin)
    assert get_recipe(db, CAKE)["recipeCategory"] == "Breads And Rolls"
    assert history_count(db) == 0


def test_last_category_cant_go(admin, db, db_path):
    for name in categories.names(db)[1:]:
        act(admin, action="remove", name=name, move_to="Appetizers")
    flashes(admin)
    act(admin, action="remove", name="Appetizers")
    assert categories.names(db) == ["Appetizers"]


def test_needs_csrf_token(admin, db_path, db):
    act(admin, action="add", new_name="Sneaky", csrf_token="wrong")
    assert "Sneaky" not in categories.names(db)


# ------------------------------------------------------------ categories not on the list
def test_unlisted_category_shown_and_added(admin, db, db_path):
    # e.g. a deleted recipe restored after its category was removed
    set_category(db, BREAD, "Old Breads")
    text = page(admin)
    assert "Not on the list" in text and "Old Breads" in text
    act(admin, action="add", new_name="Old Breads")
    assert "Old Breads" in categories.names(db)
    assert "Not on the list" not in page(admin)


def test_unlisted_category_recipes_moved(admin, db, db_path):
    set_category(db, BREAD, "Old Breads")
    act(admin, action="remove", name="Old Breads", move_to="Breads And Rolls")
    assert "Removed Old Breads - 1 recipe moved to Breads And Rolls" in flashes(admin)
    assert get_recipe(db, BREAD)["recipeCategory"] == "Breads And Rolls"


def test_restored_recipe_with_a_removed_category(admin, db, db_path):
    login_as(admin, ALICE)
    admin.post("/delete_recipe", data={"recipe_id": CAKE})
    login_as(admin, ADMIN)
    act(admin, action="remove", name="Desserts")            # empty now
    admin.post("/restore_recipe", data={"recipe_id": CAKE})
    assert get_recipe(db, CAKE)["recipeCategory"] == "Desserts"
    assert "Not on the list" in page(admin)
    page_text = html.unescape(admin.get(f"/edit_recipe?recipe_id={CAKE}").data.decode())
    assert "This recipe's category, “Desserts”, isn't one of this site's" in page_text


# ------------------------------------------------------------ the cookbook
def test_cookbook_follows_the_list(db_path, db):
    categories.move(db, "Soups", -1)
    for _ in range(12):
        categories.move(db, "Soups", -1)                  # to the top
    sections = [s["name"] for s in cookbook.load_sections(db_path)]
    assert sections[0] == "Soups"
