"""
Permissions: who can reach which page or action.

Visitors: logged out (None), a regular user who is NOT the author (Bob,
for Alice's cake), the author (Alice) and an admin.
"""
import pytest

from conftest import ADMIN, ALICE, BOB, CAKE, CSRF, flashes, get_recipe, login_as


def visit(client, who):
    if who:
        login_as(client, who)


# ------------------------------------------------ pages that need a login
@pytest.mark.parametrize("method, url", [
    ("get", "/edit_recipe?recipe_id=new"),
    ("get", f"/edit_recipe?recipe_id={CAKE}"),
    ("post", "/save_recipe"),
    ("post", "/delete_recipe"),
    ("get", "/import_recipe"),
    ("post", "/import_recipe"),
    ("post", "/update_tags"),
    ("get", "/change_password"),
    ("post", "/change_password"),
    ("get", "/tags"),
    ("post", "/tags"),
])
def test_logged_out_visitors_are_sent_to_login(client, method, url):
    response = getattr(client, method)(url)
    assert response.status_code == 302
    assert response.location.endswith("/login")


@pytest.mark.parametrize("url", [
    "/", "/login", "/list_recipes?category=Desserts", f"/view_recipe?recipe_id={CAKE}",
])
def test_public_pages_need_no_login(client, url):
    assert client.get(url).status_code == 200


# ------------------------------------------------ editing a recipe
@pytest.mark.parametrize("who, allowed", [(BOB, False), (ALICE, True), (ADMIN, True)])
def test_edit_page_only_for_author_or_admin(client, who, allowed):
    visit(client, who)
    response = client.get(f"/edit_recipe?recipe_id={CAKE}")
    if allowed:
        assert response.status_code == 200
        assert b"Chocolate Cake" in response.data
    else:
        assert response.status_code == 302
        assert f"/view_recipe?recipe_id={CAKE}" in response.location
        assert "Must be author or admin to edit recipe" in flashes(client)


@pytest.mark.parametrize("who", [BOB, ALICE, ADMIN])
def test_any_logged_in_user_can_start_a_new_recipe(client, who):
    visit(client, who)
    assert client.get("/edit_recipe?recipe_id=new").status_code == 200


def cake_form(**changes):
    form = {"uuid": CAKE, "category": "Desserts", "recipe_name": "Changed Cake",
            "author": BOB, "ingred[]": ["flour"], "directions[]": ["bake"]}
    form.update(changes)
    return form


@pytest.mark.parametrize("who, allowed", [(BOB, False), (ALICE, True), (ADMIN, True)])
def test_saving_a_recipe_only_for_author_or_admin(client, db, who, allowed):
    visit(client, who)
    client.post("/save_recipe", data=cake_form())
    cake = get_recipe(db, CAKE)
    if allowed:
        assert cake["name"] == "Changed Cake"
    else:
        assert cake["name"] == "Chocolate Cake"
        assert "Must be author or admin to edit recipe" in flashes(client)
    # The author can never be changed through the form (it said Bob)
    assert cake["author"] == ALICE


@pytest.mark.parametrize("who, shown", [(None, False), (BOB, False), (ALICE, True), (ADMIN, True)])
def test_edit_link_only_shown_to_author_or_admin(client, who, shown):
    visit(client, who)
    page = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert (f"edit_recipe?recipe_id={CAKE}" in page) == shown


# ------------------------------------------------ deleting a recipe
@pytest.mark.parametrize("who, allowed", [(BOB, False), (ALICE, True), (ADMIN, True)])
def test_delete_only_for_author_or_admin(client, db, who, allowed):
    visit(client, who)
    client.post("/delete_recipe", data={"recipe_id": CAKE, "csrf_token": CSRF})
    assert (get_recipe(db, CAKE) is None) == allowed
    if not allowed:
        assert "Must be author or admin to delete recipe" in flashes(client)


def test_delete_ignores_an_author_sent_by_the_browser(client, db):
    login_as(client, BOB)
    client.post("/delete_recipe", data={"recipe_id": CAKE, "csrf_token": CSRF, "author": BOB})
    client.post(f"/delete_recipe?author={BOB}", data={"recipe_id": CAKE, "csrf_token": CSRF})
    assert get_recipe(db, CAKE) is not None


# ------------------------------------------------ tag admin page
@pytest.mark.parametrize("who, allowed", [(BOB, False), (ALICE, False), (ADMIN, True)])
def test_tag_admin_only_for_admins(client, db, who, allowed):
    visit(client, who)
    response = client.get("/tags")
    client.post("/tags", data={"create_tag": "new-tag", "tag_color": "badge-success",
                                   "csrf_token": CSRF})
    created = db.execute("SELECT 1 FROM tag_tbl WHERE tag_name='new-tag'").fetchone()
    if allowed:
        assert response.status_code == 200
        assert created
    else:
        assert response.status_code == 302 and response.location.endswith("/")
        assert not created
        assert "Must be an admin to manage tags" in flashes(client)


def test_admin_menu_only_for_admins(client):
    login_as(client, ALICE)
    page = client.get("/").data.decode()
    assert "navbarAdminDropdown" not in page and "Site Settings" not in page
    assert "Signed in as Alice" in page and "Change Password" in page and "Logout" in page
    login_as(client, ADMIN)
    page = client.get("/").data.decode()
    assert "navbarAdminDropdown" in page
    admin_menu = page[page.index("navbarAdminDropdown"):page.index("navbarUserDropdown")]
    for item in ["Recipe Categories", ">Tags<", "Recently Deleted", ">Users<", "Site Settings"]:
        assert item in admin_menu
    account_menu = page[page.index("navbarUserDropdown"):]
    assert "Site Settings" not in account_menu and "Logout" in account_menu
