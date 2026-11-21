"""
Admin > Download Everything: every recipe (schema.org JSON) and the
printable cookbook in one ZIP, with no email addresses or accounts.
"""
import io
import json
import zipfile
from datetime import datetime

import pytest

import app as app_module
import config
from conftest import ADMIN, ALICE, BOB, BREAD, CAKE, PASSWORD, SOUP, login_as, md5
from helpers.export import safe_file_name
from helpers.recipe_db import RecipeDB


@pytest.fixture
def pdf(tmp_path, monkeypatch):
    """No cookbook built yet (tests write one when they need it)."""
    path = tmp_path / "data" / "cookbook.pdf"
    path.parent.mkdir()
    monkeypatch.setattr(config, "COOKBOOK_PDF", str(path))
    monkeypatch.setattr(app_module, "PC_COOKBOOK_PDF", str(tmp_path / "static" / "cookbook.pdf"))
    return path


@pytest.fixture
def admin(client, pdf):
    login_as(client, ADMIN)
    return client


def download(client):
    response = client.get("/download_everything/zip")
    assert response.status_code == 200
    assert response.mimetype == "application/zip"
    data = response.data
    response.close()
    return response, zipfile.ZipFile(io.BytesIO(data))


def recipes_in(z):
    return {r["identifier"]: r for r in json.loads(z.read("recipes.json"))}


def test_admin_menu_links_to_the_page(admin):
    assert "/download_everything" in admin.get("/").data.decode()


def test_page_says_what_is_in_it(admin):
    page = admin.get("/download_everything").data.decode()
    assert "All 3 recipes" in page and "No printable cookbook yet" in page
    assert 'href="/download_everything/zip"' in page


@pytest.mark.parametrize("url", ["/download_everything", "/download_everything/zip"])
def test_only_admins_can_download(client, pdf, url):
    login_as(client, ALICE)
    response = client.get(url)
    assert response.status_code == 302
    assert "zip" not in response.mimetype


def test_zip_has_every_recipe_as_schema_org(admin):
    response, z = download(admin)
    assert response.headers["Content-Disposition"].startswith("attachment;")
    assert sorted(z.namelist()) == ["README.txt", "recipes.json"]
    recipes = recipes_in(z)
    assert set(recipes) == {CAKE, SOUP, BREAD}
    cake = recipes[CAKE]
    assert cake["@type"] == "Recipe" and cake["name"] == "Chocolate Cake"
    assert cake["recipeIngredient"] == ["2 cups flour", "1 cup cocoa powder"]
    assert cake["author"] == {"@type": "Person", "name": "Alice"}
    assert cake["url"].endswith(f"/view_recipe?recipe_id={CAKE}")
    assert "All 3 recipes" in z.read("README.txt").decode()


def test_recipes_are_sorted_by_name(admin):
    _, z = download(admin)
    names = [r["name"] for r in json.loads(z.read("recipes.json"))]
    assert names == ["Chicken Soup", "Chocolate Cake", "Garlic Bread"]


def test_tags_and_comments_come_along_by_name(admin, db):
    RecipeDB(db).add_comment(SOUP, BOB, "Add a bay leaf")
    RecipeDB(db).add_comment(SOUP, "gone@example.com", "From someone no longer here")
    _, z = download(admin)
    soup = recipes_in(z)[SOUP]
    assert soup["keywords"] == "quick"
    first, second = soup["comment"]
    assert first["text"] == "Add a bay leaf" and first["author"]["name"] == "Bob"
    assert second["text"] == "From someone no longer here" and "author" not in second


def test_no_email_addresses_or_passwords(admin, db):
    RecipeDB(db).add_comment(CAKE, ALICE, "Lovely")
    _, z = download(admin)
    everything = b"".join(z.read(name) for name in z.namelist()).decode()
    assert "@example.com" not in everything
    assert md5(PASSWORD) not in everything


def test_cookbook_is_included_under_its_title(admin, pdf):
    pdf.write_bytes(b"%PDF-1.4 test book")
    _, z = download(admin)
    assert "A Family Cookbook.pdf" in z.namelist()
    assert z.read("A Family Cookbook.pdf") == b"%PDF-1.4 test book"
    assert "A Family Cookbook.pdf" in z.read("README.txt").decode()


def test_zip_is_named_after_the_site(admin):
    response, _ = download(admin)
    today = datetime.now().strftime("%Y-%m-%d")
    assert f"Jane's Kitchen {today}.zip" in response.headers["Content-Disposition"]


def test_download_is_logged(admin, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    download(admin)
    assert any(r.getMessage() == f"DOWNLOAD everything (3 recipes) by {ADMIN}" for r in caplog.records)


@pytest.mark.parametrize("name, expected", [
    ("Jane's Kitchen", "Jane's Kitchen"),
    ('A/B: "best"?', "AB best"),
    ("...", "recipes"),
])
def test_safe_file_name(name, expected):
    assert safe_file_name(name) == expected
