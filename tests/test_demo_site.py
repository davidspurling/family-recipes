"""
scripts/make_demo_site.py: a demo copy of the site with made-up recipes and
people (scripts/demo_data.json), for trying the site and for screenshots.
"""
import json
import os
import sqlite3
import sys

import pytest

import app as app_module
import config
from conftest import PROJECT_ROOT

sys.path.insert(0, os.path.join(PROJECT_ROOT, "scripts"))
import make_demo_site  # noqa: E402

with open(make_demo_site.DEMO_DATA, encoding="utf-8") as f:
    DEMO = json.load(f)


@pytest.fixture
def demo(tmp_path, monkeypatch):
    """A demo site, wired into the app like a real data folder."""
    make_demo_site.make_demo_site(str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "recipe.db"))
    app_module.app.config["TESTING"] = True
    return sqlite3.connect(tmp_path / "recipe.db")


def test_demo_has_everything(demo):
    def count(table):
        return demo.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    assert count("recipe_tbl") == len(DEMO["recipes"])
    assert count("users") == len(DEMO["users"])
    assert count("tag_tbl") == len(DEMO["tags"])
    assert count("recipe_comments_tbl") > 0
    assert count("recipe_history_tbl") > 0        # a recipe with an earlier version


def test_demo_people_are_made_up():
    for user in DEMO["users"]:
        assert user["email"].endswith("@example.com")
    authors = {recipe["author"] for recipe in DEMO["recipes"]}
    commenters = {c["by"] for recipe in DEMO["recipes"] for c in recipe.get("comments", [])}
    assert authors | commenters <= {user["email"] for user in DEMO["users"]}


def test_demo_uses_the_sites_categories_and_tags():
    for recipe in DEMO["recipes"]:
        assert recipe["category"] in config.STARTING_CATEGORIES, recipe["name"]
        assert set(recipe.get("tags", [])) <= set(DEMO["tags"]), recipe["name"]
    assert set(DEMO["tags"].values()) <= set(config.TAG_COLOR_CHOICES)


def test_demo_login_and_every_recipe_page(demo):
    client = app_module.app.test_client()
    with client.session_transaction() as s:
        s["csrf_token"] = "t"
    response = client.post("/auth_user", data={"user_email": DEMO["users"][0]["email"],
                                               "password": DEMO["password"], "csrf_token": "t"})
    assert response.status_code == 302
    with client.session_transaction() as s:
        assert s.get("user_email") == DEMO["users"][0]["email"]
    home = client.get("/").data.decode()
    assert DEMO["site_name"].replace("'", "&#39;") in home
    for (recipe_id,) in demo.execute("SELECT recipe_id FROM recipe_tbl"):
        assert client.get(f"/view_recipe?recipe_id={recipe_id}").status_code == 200, recipe_id


def test_wont_overwrite_a_site(tmp_path):
    make_demo_site.make_demo_site(str(tmp_path))
    with pytest.raises(SystemExit, match="already exists"):
        make_demo_site.make_demo_site(str(tmp_path))
