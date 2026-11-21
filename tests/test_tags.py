"""
Tags have their own colors (no tag categories): the Tags page adds tags,
changes their colors and deletes them.
"""
import html
import sqlite3

import pytest

from helpers import db_setup
from conftest import ADMIN, ALICE, CSRF, flashes, login_as


def colors(path):
    con = sqlite3.connect(path)
    try:
        return dict(con.execute("SELECT tag_name, tag_color FROM tag_tbl"))
    finally:
        con.close()


def test_new_database_has_colors_not_categories(tmp_path):
    path = str(tmp_path / "new.db")
    db_setup.init_db(path)
    con = sqlite3.connect(path)
    assert [r[1] for r in con.execute("PRAGMA table_info(tag_tbl)")] == ["tag_name", "tag_color"]
    con.close()


# ------------------------------------------------------------ badges
def test_badges_use_each_tags_color(client, db):
    db.execute("UPDATE tag_tbl SET tag_color = 'badge-dark' WHERE tag_name = 'quick'")
    db.commit()
    page = client.get("/").data.decode()
    assert 'badge badge-dark" href=\'list_recipes?tag_name=quick\'' in page
    assert 'badge badge-danger" href=\'list_recipes?tag_name=holiday\'' in page


# ------------------------------------------------------------ the Tags page
@pytest.fixture
def admin(client):
    login_as(client, ADMIN)
    return client


def post(client, **data):
    return client.post("/tags", data={"csrf_token": CSRF, **data})


def test_page_lists_tags_with_colors_and_counts(admin):
    text = html.unescape(admin.get("/tags").data.decode())
    assert '<span class="h6 badge badge-success">quick</span>' in text
    assert '<a href="/list_recipes?tag_name=quick">1</a>' in text
    assert "Category" not in text


def test_add_a_tag(admin, db_path, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    post(admin, create_tag="  pie   night ", tag_color="bg-purple-custom")
    assert colors(db_path)["pie night"] == "bg-purple-custom"
    assert "Added pie night" in flashes(admin)
    assert any(r.getMessage() == f"TAG      by {ADMIN} - added pie night (Purple)" for r in caplog.records)


def test_new_tag_is_gray_unless_chosen(admin, db_path):
    post(admin, create_tag="brunch")
    assert colors(db_path)["brunch"] == "badge-secondary"


def test_change_a_color(admin, db_path):
    post(admin, recolor_tag="quick", tag_color="badge-dark")
    assert colors(db_path)["quick"] == "badge-dark"
    assert "quick is now black" in flashes(admin)


def test_delete_a_tag(admin, db, db_path):
    post(admin, delete_tag="quick")
    assert "quick" not in colors(db_path)
    assert db.execute("SELECT COUNT(*) FROM recipe_tags_tbl WHERE tag_name = 'quick'").fetchone()[0] == 0


@pytest.mark.parametrize("data, message", [
    ({"create_tag": "   "}, "Give the tag a name"),
    ({"create_tag": "x" * 31}, "30 characters or fewer"),
    ({"create_tag": "Quick"}, "There's already a tag called quick"),
    ({"create_tag": "new", "tag_color": 'badge-dark" onclick="x'}, "Pick one of the colors"),
    ({"recolor_tag": "quick", "tag_color": "red"}, "Pick one of the colors"),
    ({"recolor_tag": "gone", "tag_color": "badge-dark"}, "isn't there any more"),
    ({"delete_tag": "gone"}, "isn't there any more"),
])
def test_mistakes_are_refused(admin, db_path, data, message):
    before = colors(db_path)
    post(admin, **data)
    assert any(message in m for m in flashes(admin))
    assert colors(db_path) == before


def test_non_admins_refused(client, db_path):
    login_as(client, ALICE)
    post(client, recolor_tag="quick", tag_color="badge-dark")
    assert "Must be an admin to manage tags" in flashes(client)
    assert colors(db_path)["quick"] == "badge-success"
