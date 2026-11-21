"""
Importing a recipe from a web page.

The real web fetch is replaced with sample results in the formats recipe
sites actually publish (schema.org Recipe data), so no internet is needed.
"""
import os
import subprocess
import sys

import pytest
import scrape_schema_recipe

from helpers import import_recipe as import_module
from conftest import ALICE, BOB, PROJECT_ROOT, flashes, login_as

URL = "https://recipes.example.com/pancakes"


def fake_site(monkeypatch, result=None, error=None):
    calls = []

    def fake_fetch(url):
        calls.append(url)
        if error:
            raise error
        return "<html>the page</html>"

    monkeypatch.setattr(import_module, "fetch_page", fake_fetch)
    monkeypatch.setattr(scrape_schema_recipe, "loads", lambda html, python_objects=False: result)
    return calls


def test_starting_the_site_doesnt_load_the_import_libraries(tmp_path):
    # They're large and only the import page needs them (see import_recipe.py).
    # A fresh Python, because the tests themselves have loaded them already.
    check = ("import sys, app; "
             "print(sorted(m for m in ('requests', 'scrape_schema_recipe') if m in sys.modules))")
    env = dict(os.environ, RECIPE_DATA_DIR=str(tmp_path))
    done = subprocess.run([sys.executable, "-c", check], cwd=PROJECT_ROOT, env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


def recipe(**instructions):
    base = {"name": "Fluffy Pancakes",
            "recipeIngredient": ["1 cup flour", "1 egg", "1 cup milk"]}
    base.update(instructions)
    return [base]


def do_import(client):
    login_as(client, ALICE)
    return client.post("/import_recipe", data={"recipe_url": URL})


STEPS = ["Whisk the batter.", "Fry until golden."]


@pytest.mark.parametrize("instructions", [
    # Steps as structured HowToStep items (most common)
    [{"@type": "HowToStep", "text": s} for s in STEPS],
    # Steps as plain text strings
    STEPS,
    # Steps grouped into sections
    [{"@type": "HowToSection", "name": "Cook",
      "itemListElement": [{"@type": "HowToStep", "text": s} for s in STEPS]}],
], ids=["structured-steps", "plain-text-steps", "sections"])
def test_import_step_formats(client, monkeypatch, instructions):
    calls = fake_site(monkeypatch, recipe(recipeInstructions=instructions))
    response = do_import(client)
    page = response.data.decode()

    assert calls == [URL]
    assert response.status_code == 200
    assert "Fluffy Pancakes" in page
    assert "1 cup flour" in page
    for step in STEPS:
        assert step in page
    assert 'action="/save_recipe"' in page   # opens in the editor, ready to save


def test_import_steps_as_one_block_of_text(client, monkeypatch):
    fake_site(monkeypatch, recipe(recipeInstructions="Whisk the batter. Fry until golden."))
    page = do_import(client).data.decode()
    assert "Whisk the batter. Fry until golden." in page


def test_import_sets_author_to_the_importer(client, monkeypatch):
    fake_site(monkeypatch, recipe(recipeInstructions=STEPS))
    result = import_module.scrape_url(URL, ALICE)
    assert result["author"] == ALICE
    assert result["uuid"] and result["dateCreated"]


def test_import_tidies_spacing_but_keeps_real_characters(client, monkeypatch):
    fake_site(monkeypatch, [{
        "name": "Soup",
        "recipeIngredient": ["1 cup\tstock\n", "½ cup jalapeños", "  2  eggs​ "],
        "recipeInstructions": "Heat it\r\ngently.",
    }])
    result = import_module.scrape_url(URL, ALICE)
    # Odd spaces and line breaks become single spaces; fractions and
    # accented letters are kept; invisible characters are removed.
    assert result["recipeIngredient"] == ["1 cup stock", "½ cup jalapeños", "2 eggs"]
    assert result["recipeInstruction"] == ["Heat it gently."]


def test_page_with_no_recipe(client, monkeypatch):
    fake_site(monkeypatch, [])
    response = do_import(client)
    assert response.status_code == 200
    assert b"Couldn&#39;t find a recipe at that URL" in response.data or \
           b"Couldn't find a recipe at that URL" in response.data


def test_recipe_missing_fields_does_not_crash(client, monkeypatch):
    fake_site(monkeypatch, [{"name": "Mystery"}])   # no ingredients or steps
    response = do_import(client)
    assert response.status_code == 200
    assert b"Mystery" in response.data


def test_site_that_fails_to_load(client, monkeypatch):
    fake_site(monkeypatch, error=ConnectionError("site down"))
    response = do_import(client)
    assert response.status_code == 200
    assert b"find a recipe at that URL" in response.data


def test_import_form_shown_without_url(client):
    login_as(client, ALICE)
    response = client.get("/import_recipe")
    assert response.status_code == 200
    assert b"recipe_url" in response.data


def test_cancel_after_import_goes_home_not_to_a_missing_recipe(client, monkeypatch):
    # Was broken: Cancel went to the (never saved) recipe's page - "Recipe not found"
    fake_site(monkeypatch, recipe(recipeInstructions=STEPS))
    page = do_import(client).data.decode()
    assert 'href="/cancel_recipe?imported=1" class="btn btn-link ml-auto" role="button">Cancel' in page
    assert "view_recipe?recipe_id=" not in page
    assert 'form="deleteForm"' not in page                 # nothing to delete yet
    response = client.get("/cancel_recipe?imported=1")
    assert response.location.endswith("/")
    assert "Import canceled - the recipe wasn't saved" in flashes(client)


def test_named_sections_become_headings(client, monkeypatch):
    fake_site(monkeypatch, recipe(recipeInstructions=[
        {"@type": "HowToSection", "name": "Pancakes",
         "itemListElement": [{"@type": "HowToStep", "text": s} for s in STEPS]},
        {"@type": "HowToSection", "name": " For the  syrup ",
         "itemListElement": [{"@type": "HowToStep", "text": "Warm the maple syrup."}]},
        {"@type": "HowToSection", "name": "Empty", "itemListElement": []},
        {"@type": "HowToSection", "itemListElement": [{"@type": "HowToStep", "text": "Serve."}]},
    ]))
    result = import_module.scrape_url(URL, ALICE)
    assert result["recipeInstruction"] == ["***Pancakes***", *STEPS, "***For the syrup***",
                                           "Warm the maple syrup.", "Serve."]
    # ...and the editor shows them as section headings
    page = do_import(client).data.decode()
    assert page.count("entry input-group mb-2 is-heading") == 2
    assert 'value="1"' in page and "For the syrup</textarea>" in page


# ------------------------------------------------------------ this site's own recipe pages
def test_this_sites_recipe_pages_can_be_imported(client, db, monkeypatch):
    import json as json_module
    import re
    row = db.execute("SELECT recipe_json FROM recipe_tbl WHERE recipe_id = 'recipe-cake'").fetchone()
    recipe = json_module.loads(row[0])
    recipe.update({"story": "Gran's favorite </script> cake",
                   "recipeIngredient": ["***Cake***", "2 cups flour", "***Frosting***", "1 cup sugar"],
                   "recipeInstruction": ["Preheat the oven.", "***Cake***", "Mix.", "Bake.",
                                         "***Frosting***", "Whip."]})
    db.execute("UPDATE recipe_tbl SET recipe_json = ? WHERE recipe_id = 'recipe-cake'", (json_module.dumps(recipe),))
    db.commit()

    page = client.get("/view_recipe?recipe_id=recipe-cake").data.decode()
    data = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S).group(1)
    assert "@" not in data.replace('"@context"', "").replace('"@type"', "")   # no email addresses
    assert json_module.loads(data)["author"] == {"@type": "Person", "name": "Alice"}
    assert page.count("</script>") == page.count("<script")                    # the story can't end the block early

    monkeypatch.setattr(import_module, "fetch_page", lambda url: page)
    imported = import_module.scrape_url("https://family.example/view_recipe?recipe_id=recipe-cake", BOB)
    assert imported["name"] == "Chocolate Cake"
    assert imported["recipeIngredient"] == ["Cake:", "2 cups flour", "Frosting:", "1 cup sugar"]
    assert imported["recipeInstruction"] == ["Preheat the oven.", "***Cake***", "Mix.", "Bake.",
                                             "***Frosting***", "Whip."]
    assert imported["author"] == BOB                                           # the importer is the new author
