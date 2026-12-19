"""
Site basics: page titles, 30-day logins, browser caching,
cooking helpers and print styles on the recipe page, icons.
"""
from datetime import timedelta
import os

import pytest

import app as app_module
from conftest import ALICE, CAKE, PASSWORD, login_as


def title(html):
    return html.split("<title>", 1)[1].split("</title>", 1)[0]


# ------------------------------------------------------------ page titles
def test_recipe_page_title_names_the_recipe(client):
    assert title(client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()) == \
        "Chocolate Cake &middot; Jane&#39;s Kitchen"


@pytest.mark.parametrize("url, expected", [
    ("/", "Jane&#39;s Kitchen"),
    ("/list_recipes?category=Desserts", "Desserts &middot; Jane&#39;s Kitchen"),
    ("/list_recipes?tag_name=quick", "Tag: quick &middot; Jane&#39;s Kitchen"),
    ("/login", "Login &middot; Jane&#39;s Kitchen"),
])
def test_other_page_titles(client, url, expected):
    assert title(client.get(url).data.decode()) == expected


def test_search_and_edit_titles(client):
    assert title(client.post("/list_recipes", data={"search": "cake"}).data.decode()).startswith("Search: cake")
    login_as(client, ALICE)
    assert title(client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode()).startswith("Edit Chocolate Cake")


# ------------------------------------------------------------ logins and caching
def test_login_lasts_30_days(client):
    response = client.post("/auth_user", data={"user_email": ALICE, "password": PASSWORD})
    cookie = response.headers["Set-Cookie"]
    assert "Expires=" in cookie
    assert app_module.app.permanent_session_lifetime == timedelta(days=30)


def test_static_files_cached_for_a_day(client):
    response = client.get("/static/css/mystyles.css")
    assert "max-age=86400" in response.headers["Cache-Control"]
    response.close()


def test_static_file_addresses_change_when_the_file_does(client):
    # so after a deploy browsers fetch the new file, not the one they kept
    css = os.path.join(app_module.app.static_folder, "css", "mystyles.css")
    page = client.get("/").data.decode()
    assert f'/static/css/mystyles.css?v={int(os.path.getmtime(css))}"' in page


# ------------------------------------------------------------ recipe page helpers
def test_recipe_page_has_cooking_helpers(client):
    page = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert 'id="wakeLockBtn"' in page and "navigator.wakeLock" in page
    assert '<ol style="padding-left: 1.4em;" class="steps">' in page
    assert "window.print()" in page
    # tags section is left out of printouts
    assert page.index('class="hidden-print"') < page.index("fa-tags")


def test_one_print_button_with_a_menu(client):
    page = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    actions = page.split('class="hidden-print hidden-xs title-actions"')[1].split("</h1>")[0]
    assert actions.count("fa-print") == 1                     # one printer icon...
    assert 'data-toggle="dropdown"' in actions                 # ...that opens a menu
    assert "Full page</a>" in actions and "window.print()" in actions
    assert "Recipe card</a>" in actions and f"/recipe_card?recipe_id={CAKE}" in actions


def test_print_styles_hide_site_chrome(client):
    css = client.get("/static/css/mystyles.css").data.decode()
    assert "@media print" in css and "nav.navbar" in css and ".hidden-print" in css


# ------------------------------------------------------------ icons
def test_icons_and_manifest_are_linked_and_served(client):
    import json
    page = client.get("/").data.decode()
    for name in ["favicon.ico", "icon.svg", "apple-touch-icon.png"]:
        assert f"/icons/{name}" in page
        response = client.get(f"/icons/{name}")
        assert response.status_code == 200, name
        response.close()
    assert 'rel="manifest" href="/site.webmanifest"' in page
    response = client.get("/site.webmanifest")
    assert response.mimetype == "application/manifest+json"
    manifest = json.loads(response.data)
    response.close()
    assert manifest["name"] == "Jane's Kitchen"
    for icon in manifest["icons"]:
        r = client.get(icon["src"])
        assert r.status_code == 200, icon["src"]
        r.close()


def test_built_in_icons_are_all_there():
    import config
    config.check_icon_dir(os.path.join(config.BASE_DIR, "static", "images"))


def test_a_site_can_use_its_own_icons(client, monkeypatch, tmp_path):
    import config
    for name in config.ICON_FILES:
        (tmp_path / name).write_bytes(b"own " + name.encode())
    monkeypatch.setattr(config, "ICON_DIR", str(tmp_path))
    response = client.get("/icons/icon-192.png")
    assert response.data == b"own icon-192.png"
    response.close()


def test_icon_folder_missing_a_file_stops_the_site(tmp_path):
    import config
    (tmp_path / "icon.svg").write_text("<svg/>")
    with pytest.raises(RuntimeError, match="missing favicon.ico, apple-touch-icon.png"):
        config.check_icon_dir(str(tmp_path))


@pytest.mark.parametrize("name", ["secret_key", "..%2Fapp.py", "recipe.db"])
def test_only_icon_files_are_served_from_the_icon_folder(client, name):
    assert client.get(f"/icons/{name}").status_code == 404
