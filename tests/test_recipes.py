"""
Recipes from start to finish: create, view, edit, delete - and the
database's history table recording old versions.
"""
import re

from conftest import ADMIN, ALICE, BOB, CAKE, CSRF, SOUP, flashes, get_recipe, login_as


def history_count(db, recipe_id):
    return db.execute("SELECT COUNT(*) FROM recipe_history_tbl WHERE recipe_id = ?",
                      (recipe_id,)).fetchone()[0]


def new_recipe_id(client):
    """Open the 'new recipe' page and read the id it generated."""
    page = client.get("/edit_recipe?recipe_id=new").data.decode()
    return re.search(r"name='uuid' class='form-control' value = '([0-9a-f-]+)'", page).group(1)


def test_create_view_edit_delete(client, db):
    login_as(client, ALICE)

    # Create
    recipe_id = new_recipe_id(client)
    response = client.post("/save_recipe", data={
        "uuid": recipe_id, "category": "Salads", "recipe_name": "Green Salad",
        "author": "someone-else@example.com",
        "ingred[]": ["1 lettuce", "2 tomatoes"], "directions[]": ["Chop.", "Toss."],
    })
    assert response.location.endswith(f"/view_recipe?recipe_id={recipe_id}")
    saved = get_recipe(db, recipe_id)
    assert saved["name"] == "Green Salad"
    assert saved["recipeCategory"] == "Salads"
    assert saved["recipeIngredient"] == ["1 lettuce", "2 tomatoes"]
    assert saved["recipeInstruction"] == ["Chop.", "Toss."]
    assert saved["author"] == ALICE          # the person saving, not the form's value
    assert saved["dateCreated"] and saved["dateModified"]

    # View
    page = client.get(f"/view_recipe?recipe_id={recipe_id}").data.decode()
    for text in ["Green Salad", "1 lettuce", "Toss."]:
        assert text in page

    # Edit
    client.post("/save_recipe", data={
        "uuid": recipe_id, "category": "Salads", "recipe_name": "Big Green Salad",
        "ingred[]": ["2 lettuces"], "directions[]": ["Chop."],
    })
    edited = get_recipe(db, recipe_id)
    assert edited["name"] == "Big Green Salad"
    assert edited["recipeIngredient"] == ["2 lettuces"]
    assert edited["dateCreated"] == saved["dateCreated"]   # unchanged by editing

    # Delete
    client.post("/delete_recipe", data={"recipe_id": recipe_id, "csrf_token": CSRF})
    assert get_recipe(db, recipe_id) is None
    assert "Deleted Big Green Salad" in flashes(client)


def test_history_records_old_version_on_edit_and_delete(client, db):
    login_as(client, ALICE)
    assert history_count(db, CAKE) == 0

    client.post("/save_recipe", data={"uuid": CAKE, "category": "Desserts",
                                      "recipe_name": "Cake v2", "ingred[]": ["x"], "directions[]": ["y"]})
    assert history_count(db, CAKE) == 1
    old = db.execute("SELECT recipe_json FROM recipe_history_tbl WHERE recipe_id = ?", (CAKE,)).fetchone()[0]
    assert "Chocolate Cake" in old

    client.post("/delete_recipe", data={"recipe_id": CAKE, "csrf_token": CSRF})
    assert history_count(db, CAKE) == 2


def test_delete_also_removes_the_recipes_tags(client, db):
    login_as(client, BOB)
    client.post("/delete_recipe", data={"recipe_id": SOUP, "csrf_token": CSRF})
    assert db.execute("SELECT COUNT(*) FROM recipe_tags_tbl WHERE recipe_id = ?", (SOUP,)).fetchone()[0] == 0


def views(db, recipe_id=CAKE):
    row = db.execute("SELECT recipe_views FROM recipe_views_tbl WHERE recipe_id = ?", (recipe_id,)).fetchone()
    return row[0] if row else 0


def test_opening_a_recipe_page_does_not_count_a_view(client, db):
    # Search engines and scrapers fetch pages but don't run the page's script
    before = views(db)
    page = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert views(db) == before
    assert '"/count_view"' in page and f'var id = "{CAKE}"' in page


def test_the_page_script_counts_the_view(client, db):
    before = views(db)
    response = client.post("/count_view", data={"recipe_id": CAKE})   # (the form token is added)
    assert response.status_code == 204
    assert views(db) == before + 1


def test_bad_view_reports_are_ignored_quietly(client, db):
    before = views(db)
    client.post("/count_view", data={"recipe_id": CAKE, "csrf_token": "wrong"})
    client.post("/count_view", data={"recipe_id": "does-not-exist", "csrf_token": CSRF})
    assert views(db) == before
    assert views(db, "does-not-exist") == 0
    assert flashes(client) == []                              # no "form expired" message later


def test_viewing_a_missing_recipe(client, db):
    response = client.get("/view_recipe?recipe_id=does-not-exist")
    assert response.status_code == 302
    assert "Recipe not found" in flashes(client)
    # No view count is created for a recipe that doesn't exist
    assert db.execute("SELECT COUNT(*) FROM recipe_views_tbl WHERE recipe_id='does-not-exist'").fetchone()[0] == 0


def test_save_without_category_is_refused(client, db):
    login_as(client, ALICE)
    client.post("/save_recipe", data={"uuid": CAKE, "recipe_name": "No Category",
                                      "ingred[]": ["x"], "directions[]": ["y"]})
    assert get_recipe(db, CAKE)["name"] == "Chocolate Cake"


def test_updating_a_recipes_tags(client, db):
    login_as(client, ALICE)
    client.post("/update_tags", data={"recipe_id": CAKE, "selectedTags[]": ["holiday", "quick"]})
    tags = {r[0] for r in db.execute("SELECT tag_name FROM recipe_tags_tbl WHERE recipe_id = ?", (CAKE,))}
    assert tags == {"holiday", "quick"}

    client.post("/update_tags", data={"recipe_id": CAKE, "selectedTags[]": ["holiday"]})
    tags = {r[0] for r in db.execute("SELECT tag_name FROM recipe_tags_tbl WHERE recipe_id = ?", (CAKE,))}
    assert tags == {"holiday"}

    page = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert "list_recipes?tag_name=holiday" in page


def test_cancel_and_delete_on_the_editor(client):
    login_as(client, ALICE)
    new = client.get("/edit_recipe?recipe_id=new").data.decode()
    assert 'href="/cancel_recipe" class="btn btn-link ml-auto" role="button">Cancel' in new
    client.get("/cancel_recipe")
    assert "New recipe canceled - the recipe wasn't saved" in flashes(client)
    assert 'form="deleteForm"' not in new
    existing = client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode()
    assert f'href="/view_recipe?recipe_id={CAKE}" class="btn btn-link ml-auto" role="button">Cancel' in existing
    assert 'form="deleteForm"' in existing


def test_anyone_logged_in_can_tag_any_recipe(client, db):
    login_as(client, ALICE)                                   # Bob's soup
    client.post("/update_tags", data={"recipe_id": SOUP, "selectedTags[]": ["quick"]})
    assert db.execute("SELECT tag_name FROM recipe_tags_tbl WHERE recipe_id = ?", (SOUP,)).fetchall() == [("quick",)]


def test_tags_must_be_real_tags_on_real_recipes(client, db):
    login_as(client, ALICE)
    client.post("/update_tags", data={"recipe_id": CAKE, "selectedTags[]": ["quick", "<b>made-up</b>"]})
    assert db.execute("SELECT tag_name FROM recipe_tags_tbl WHERE recipe_id = ?", (CAKE,)).fetchall() == [("quick",)]

    response = client.post("/update_tags", data={"recipe_id": "no-such-recipe", "selectedTags[]": ["quick"]})
    assert "Recipe not found" in flashes(client)
    assert db.execute("SELECT COUNT(*) FROM recipe_tags_tbl WHERE recipe_id = 'no-such-recipe'").fetchone()[0] == 0

    response = client.post("/update_tags", data={"selectedTags[]": ["quick"]})   # no recipe at all
    assert response.status_code == 302                         # (was a server error)


def test_a_deleted_recipes_id_cant_be_reused(client, db):
    login_as(client, BOB)
    client.post("/delete_recipe", data={"recipe_id": SOUP})
    login_as(client, ALICE)
    page = client.post("/save_recipe", data={"uuid": SOUP, "category": "Soups", "recipe_name": "Alice's now",
                                             "ingred[]": ["x"], "directions[]": ["y"]}).data.decode()
    assert get_recipe(db, SOUP) is None                       # still deleted, still restorable
    assert "This recipe has been deleted" in page and "Alice&#39;s now" in page   # typing kept


# ------------------------------------------------------------ missing recipes
def test_edit_with_no_recipe_id(client):
    login_as(client, ALICE)
    response = client.get("/edit_recipe")
    assert response.status_code == 302
    assert "No recipe specified" in flashes(client)


def test_edit_missing_recipe(client):
    login_as(client, ALICE)
    response = client.get("/edit_recipe?recipe_id=nope")
    assert response.status_code == 302
    assert "Recipe 'nope' Not Found" in flashes(client)


def test_delete_missing_recipe(client):
    login_as(client, ADMIN)
    response = client.post("/delete_recipe", data={"recipe_id": "nope", "csrf_token": CSRF})
    assert response.status_code == 302
    assert "Recipe not found" in flashes(client)


def test_author_can_delete_own_recipe(client):
    # Was broken: the delete link sent user_id= but the route read author=
    login_as(client, ALICE)
    client.post("/delete_recipe", data={"recipe_id": CAKE, "csrf_token": CSRF})
    assert "Deleted Chocolate Cake" in flashes(client)
