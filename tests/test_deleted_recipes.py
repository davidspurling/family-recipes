"""
Recently deleted recipes: the admin page and restoring.
"""
import html

from conftest import ADMIN, ALICE, BOB, CAKE, SOUP, flashes, get_recipe, login_as


def delete(client, recipe_id=CAKE, as_user=ALICE):
    login_as(client, as_user)
    client.post("/delete_recipe", data={"recipe_id": recipe_id})


def page(client):
    with client.session_transaction() as s:
        s.pop("_flashes", None)      # drop "Deleted ..." messages so only the table is checked
    return html.unescape(client.get("/deleted_recipes").data.decode())


# ------------------------------------------------------------ access
def test_logged_out_goes_to_login(client):
    assert client.get("/deleted_recipes").location.endswith("/login")
    assert client.post("/restore_recipe", data={"recipe_id": CAKE}).location.endswith("/login")


def test_non_admins_refused(client, db):
    delete(client)
    login_as(client, BOB)
    assert client.get("/deleted_recipes").location.endswith("/")
    client.post("/restore_recipe", data={"recipe_id": CAKE})
    assert get_recipe(db, CAKE) is None
    assert "Must be an admin to see deleted recipes" in flashes(client)


def test_menu_link_for_admins_only(client):
    login_as(client, ALICE)
    assert "Recently Deleted" not in client.get("/").data.decode()
    login_as(client, ADMIN)
    assert "Recently Deleted" in client.get("/").data.decode()


# ------------------------------------------------------------ the list
def test_empty_list(client):
    login_as(client, ADMIN)
    assert "Nothing has been deleted." in page(client)


def test_deleted_recipes_listed_newest_first(client):
    delete(client, CAKE, ALICE)
    delete(client, SOUP, BOB)
    login_as(client, ADMIN)
    text = page(client)
    assert text.index("Chicken Soup") < text.index("Chocolate Cake")
    assert "Alice" in text and "Bob" in text and "Desserts" in text
    assert "Mix everything." in text           # preview of the last version


def test_shows_the_last_version_before_deleting(client):
    login_as(client, ALICE)
    client.post("/save_recipe", data={"uuid": CAKE, "category": "Desserts", "recipe_name": "Fudge Cake",
                                      "ingred[]": ["fudge"], "directions[]": ["Melt."]})
    delete(client)
    login_as(client, ADMIN)
    text = page(client)
    assert "Fudge Cake" in text and "Chocolate Cake" not in text


def test_existing_recipes_not_listed(client):
    delete(client)
    login_as(client, ADMIN)
    assert "Chicken Soup" not in page(client)


def test_comment_count_shown(client):
    login_as(client, BOB)
    client.post("/add_comment", data={"recipe_id": CAKE, "comment": "Yum"})
    client.post("/add_comment", data={"recipe_id": CAKE, "comment": "Again"})
    delete(client)
    login_as(client, ADMIN)
    assert "2 comments" in page(client)


def test_recipe_with_no_name(client, db):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_remove(recipe_json, '$.name') WHERE recipe_id = ?", (CAKE,))
    db.commit()
    delete(client)
    login_as(client, ADMIN)
    assert "(no name)" in page(client)


# ------------------------------------------------------------ restoring
def test_restore_brings_back_recipe_comments_and_history(client, db, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    login_as(client, ALICE)
    client.post("/save_recipe", data={"uuid": CAKE, "category": "Desserts", "recipe_name": "Fudge Cake",
                                      "ingred[]": ["fudge"], "directions[]": ["Melt."]})
    client.post("/add_comment", data={"recipe_id": CAKE, "comment": "Lovely"})
    delete(client)

    login_as(client, ADMIN)
    response = client.post("/restore_recipe", data={"recipe_id": CAKE})
    assert response.location.endswith(f"/view_recipe?recipe_id={CAKE}")
    assert get_recipe(db, CAKE)["name"] == "Fudge Cake"
    assert "Restored Fudge Cake - add its tags again if it had any" in flashes(client)

    text = html.unescape(client.get(f"/view_recipe?recipe_id={CAKE}").data.decode())
    assert "Lovely" in text                                    # comments back
    assert "recipe_history" in text                            # history back (2 versions)
    assert "Nothing has been deleted." in page(client)         # off the list
    assert any(r.getMessage().startswith('RESTORED "Fudge Cake"') for r in caplog.records)


def test_restore_twice_or_unknown_refused(client, db):
    delete(client)
    login_as(client, ADMIN)
    client.post("/restore_recipe", data={"recipe_id": CAKE})
    flashes(client)
    client.post("/restore_recipe", data={"recipe_id": CAKE})
    assert "That recipe isn't in the deleted list" in flashes(client)
    client.post("/restore_recipe", data={"recipe_id": "no-such-recipe"})
    assert "That recipe isn't in the deleted list" in flashes(client)
    assert db.execute("SELECT COUNT(*) FROM recipe_tbl WHERE recipe_id = ?", (CAKE,)).fetchone()[0] == 1


def test_restore_needs_csrf_token(client, db):
    delete(client)
    login_as(client, ADMIN)
    client.post("/restore_recipe", data={"recipe_id": CAKE, "csrf_token": "wrong"})
    assert get_recipe(db, CAKE) is None


def test_deleted_again_after_restore_shows_again(client, db):
    delete(client)
    login_as(client, ADMIN)
    client.post("/restore_recipe", data={"recipe_id": CAKE})
    delete(client, CAKE, ADMIN)
    assert "Chocolate Cake" in page(client)
