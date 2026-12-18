"""
Section headings in ingredients and directions ("Frosting"): set with the
editor's heading button, stored as ***Frosting***, and recognized the same way
by the recipe page, editor, card and cookbook.
"""
import html
import json

import pytest

from helpers import recipe_lines
from conftest import ALICE, CAKE, get_recipe, login_as


# ------------------------------------------------------------ the rule
@pytest.mark.parametrize("line, heading", [
    ("***Frosting***", True),
    ("  **** Filling ****", True),
    ("***** Frosting", True),
    ("************* FROSTING", True),
    ("Frost with a knife (*** see tip below)", False),   # mentions stars, isn't one
    ("1 cup sugar", False),
    ("", False),
    (None, False),
])
def test_what_counts_as_a_heading(line, heading):
    assert recipe_lines.is_heading(line) is heading


def test_heading_words():
    assert recipe_lines.heading_text("**** Filling ****") == "Filling"
    assert recipe_lines.make_heading("  Crumb Topping ") == "***Crumb Topping***"


def test_items():
    assert recipe_lines.items(["***Sauce***", "  ", "1  cup\nmilk", "***", "Stir (*** gently)"]) == [
        {"heading": True, "text": "Sauce"},
        {"heading": False, "text": "1 cup milk"},
        {"heading": False, "text": "Stir (*** gently)"},
    ]


def test_from_form():
    lines = ["Frosting", "1 cup sugar", "**Glaze**", "*** Sauce", "Bake (*** see tip)", ""]
    flags = ["1", "0", "1", "0", "0", "1"]
    assert recipe_lines.from_form(lines, flags) == [
        "***Frosting***", "1 cup sugar", "***Glaze***", "***Sauce***", "Bake (*** see tip)"]
    assert recipe_lines.from_form(["a", "b"], []) == ["a", "b"]      # no flags sent


def test_from_form_leaves_out_blank_lines():
    lines = ["1 egg", "", "  ", "2 cups flour"]
    assert recipe_lines.from_form(lines, ["0", "0", "1", "0"]) == ["1 egg", "2 cups flour"]
    assert recipe_lines.from_form(["", " "], ["0", "0"]) == []


def test_from_form_trims_spaces():
    lines = ["  2  cups   flour ", "Bake\tat 350.", "  Frosting  "]
    assert recipe_lines.from_form(lines, ["0", "0", "1"]) == [
        "2 cups flour", "Bake at 350.", "***Frosting***"]


# ------------------------------------------------------------ the editor
def save(client, ingredients, ingredient_flags, directions, direction_flags):
    return client.post("/save_recipe", data={
        "uuid": CAKE, "category": "Desserts", "recipe_name": "Chocolate Cake",
        "ingred[]": ingredients, "ingred_heading[]": ingredient_flags,
        "directions[]": directions, "directions_heading[]": direction_flags})


def test_heading_button_saves_a_heading(client, db):
    login_as(client, ALICE)
    save(client, ["Cake", "2 cups flour", "Frosting", "1 cup sugar"], ["1", "0", "1", "0"],
         ["Bake.", "Frosting", "Whip."], ["0", "1", "0"])
    saved = get_recipe(db, CAKE)
    assert saved["recipeIngredient"] == ["***Cake***", "2 cups flour", "***Frosting***", "1 cup sugar"]
    assert saved["recipeInstruction"] == ["Bake.", "***Frosting***", "Whip."]


def test_editor_shows_headings_without_stars(client, db):
    login_as(client, ALICE)
    save(client, ["Frosting", "1 cup sugar"], ["1", "0"], ["Whip."], ["0"])
    page = html.unescape(client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode())
    assert "***" not in page
    assert 'entry input-group mb-2 is-heading' in page
    assert 'value="Frosting"' in page
    assert page.count('name="ingred_heading[]" class="heading-flag" value="1"') == 1
    assert page.count('name="directions_heading[]" class="heading-flag" value="0"') == 1


def test_new_recipe_has_a_line_of_each(client):
    login_as(client, ALICE)
    page = client.get("/edit_recipe?recipe_id=new").data.decode()
    assert 'name="ingred[]"' in page and 'name="directions[]"' in page
    assert page.count("btn-heading") == 2           # headings are made with each line's H button


def test_blank_lines_dont_stop_saving_and_arent_kept(client, db):
    login_as(client, ALICE)
    page = client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode()
    ingredient_box = page.split('name="ingred[]"')[1].split(">")[0]
    assert "required" not in ingredient_box           # an empty added line doesn't block Save
    save(client, ["2 cups flour", "", "1 egg"], ["0", "0", "0"], ["Mix.", "  "], ["0", "0"])
    saved = get_recipe(db, CAKE)
    assert saved["recipeIngredient"] == ["2 cups flour", "1 egg"]
    assert saved["recipeInstruction"] == ["Mix."]


def test_steps_are_numbered_in_the_editor(client):
    login_as(client, ALICE)
    page = client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode()
    ingredients, directions = page.split('class="controls form-group directions-list"')
    assert "step-number" not in ingredients
    assert directions.count('class="input-group-text step-number"') == 2      # the cake has two steps


def test_editor_buttons(client):
    login_as(client, ALICE)
    page = client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode()
    assert '<button type="submit" class="btn btn-primary px-4">Save</button>' in page
    assert 'form="deleteForm" class="btn btn-outline-danger">Delete' in page
    # Delete is kept away from Save: first in the bar, Save last
    bar = page.split('class="edit-actions"')[1]
    assert bar.index("Delete") < bar.index("Cancel") < bar.index("Save")
    # line buttons are the quiet gray kind
    assert "btn-success" not in page and 'class="btn btn-danger' not in page
    assert page.count("btn btn-line btn-add") == 4      # 2 ingredients + 2 steps


# ------------------------------------------------------------ the recipe page
def set_lists(db, ingredients, directions):
    recipe = json.loads(db.execute("SELECT recipe_json FROM recipe_tbl WHERE recipe_id = ?", (CAKE,)).fetchone()[0])
    recipe["recipeIngredient"] = ingredients
    recipe["recipeInstruction"] = directions
    db.execute("UPDATE recipe_tbl SET recipe_json = ? WHERE recipe_id = ?", (json.dumps(recipe), CAKE))
    db.commit()


def test_recipe_page_shows_headings_in_both_lists(client, db):
    set_lists(db, ["***Frosting***", "1 cup sugar"], ["Mix.", "**** Frosting ****", "Whip."])
    page = html.unescape(client.get(f"/view_recipe?recipe_id={CAKE}").data.decode())
    assert '<b class="section-heading">Frosting</b>' in page
    assert '<li class="heading">Frosting</li>' in page
    assert "*" not in page.split('class="steps"')[1].split("</ol>")[0]


def test_a_step_mentioning_stars_is_not_a_heading(client, db):
    step = "Frost with a knife (*** see tip below)"
    set_lists(db, ["1 cup sugar"], [step])
    page = html.unescape(client.get(f"/view_recipe?recipe_id={CAKE}").data.decode())
    assert f'<li title="Tap to mark as done">{step}</li>' in page
    card = html.unescape(client.get(f"/recipe_card?recipe_id={CAKE}").data.decode())
    assert 'class="heading"' not in card.split("<body>")[1]
