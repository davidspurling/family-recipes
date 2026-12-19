"""
Site settings in the database (site name, welcome line, scale buttons, Smart): starting
values, and the admin Site Settings page.
"""
import html
import sqlite3

import pytest

import config
from helpers import db_setup, scaling, site_settings
from conftest import ADMIN, ALICE, CAKE, flashes, login_as


def stored(path):
    con = sqlite3.connect(path)
    try:
        return dict(con.execute("SELECT name, value FROM site_settings_tbl"))
    finally:
        con.close()


def loaded(path):
    con = sqlite3.connect(path)
    try:
        return site_settings.load(con)
    finally:
        con.close()


def save_to(path, **values):
    con = sqlite3.connect(path)
    try:
        site_settings.save(con, **values)
    finally:
        con.close()


# ------------------------------------------------------------ starting values
def test_new_database_gets_starting_values(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STARTING_SITE_NAME", "From The Server")
    path = str(tmp_path / "new.db")
    db_setup.init_db(path)
    values = loaded(path)
    assert values["site_name"] == "From The Server"
    assert values["home_intro"] == "A collection of our family's recipes."
    assert set(stored(path)) == set(site_settings.KEYS)
    assert values["cookbook_title"] == "A Family Cookbook"


def test_starting_values_never_overwrite_saved_ones(tmp_path, monkeypatch):
    path = str(tmp_path / "db.db")
    db_setup.init_db(path)
    save_to(path, site_name="Changed On The Page")
    monkeypatch.setattr(config, "STARTING_SITE_NAME", "Another Name")
    db_setup.init_db(path)                                   # the site restarting
    assert loaded(path)["site_name"] == "Changed On The Page"


def test_older_database_gets_them_on_first_start(tmp_path, monkeypatch):
    # a database from before this version: no settings table at all
    path = str(tmp_path / "old.db")
    sqlite3.connect(path).close()
    assert loaded(path)["site_name"]            # still works before it's added
    db_setup.init_db(path)
    assert loaded(path)["site_name"] == "Jane's Kitchen"


def test_a_damaged_value_falls_back_to_the_starting_one(db_path, db):
    con = sqlite3.connect(db_path)
    con.execute("UPDATE site_settings_tbl SET value = 'not json' WHERE name = 'site_name'")
    con.commit()
    con.close()
    assert site_settings.load(db)["site_name"] == "Jane's Kitchen"


def test_unknown_setting_refused(db_path, db):
    with pytest.raises(ValueError):
        site_settings.save(db, color="red")


# ------------------------------------------------------------ access
def test_logged_out_goes_to_login(client):
    assert client.get("/site_settings").location.endswith("/login")


def test_non_admins_refused(client, db_path, db):
    login_as(client, ALICE)
    assert client.get("/site_settings").location.endswith("/")
    client.post("/site_settings", data={"site_name": "Hacked", "home_intro": ""})
    assert "Must be an admin to change site settings" in flashes(client)
    assert site_settings.load(db)["site_name"] == "Jane's Kitchen"


def test_menu_link_for_admins_only(client):
    login_as(client, ALICE)
    assert "Site Settings" not in client.get("/").data.decode()
    login_as(client, ADMIN)
    assert "Site Settings" in client.get("/").data.decode()


# ------------------------------------------------------------ the page
def form(**overrides):
    """The page's form as it comes, with any changes."""
    values = site_settings.starting_values()
    data = {"site_name": "Jane's Kitchen", "home_intro": values["home_intro"], "scaling_on": "1",
            "smart_scaling_on": "1", "nutrition_on": "1"}
    data.update(overrides)
    return {key: value for key, value in data.items() if value is not None}   # None: left out


@pytest.fixture
def admin(client):
    login_as(client, ADMIN)
    return client


def page(client):
    with client.session_transaction() as s:
        s.pop("_flashes", None)
    return html.unescape(client.get("/site_settings").data.decode())


def test_page_shows_current_settings(admin):
    text = page(admin)
    assert 'value="Jane\'s Kitchen"' in text and "A collection of our family's recipes." in text
    assert "Recipe Categories</a> page" in text and "Tags</a> page" in text
    assert "Tag categories" not in text


def test_save_name_and_welcome_line(admin, db_path, caplog, db):
    caplog.set_level("INFO", logger="recipe_activity")
    admin.post("/site_settings", data=form(site_name="  Gran's  Kitchen ", home_intro="Hello all"))
    assert "Saved site settings" in flashes(admin)
    values = site_settings.load(db)
    assert values["site_name"] == "Gran's Kitchen" and values["home_intro"] == "Hello all"
    text = html.unescape(admin.get("/").data.decode())
    assert 'class="navbar-brand" href="/">Gran\'s Kitchen</a>' in text and "<p>Hello all</p>" in text
    assert any(r.getMessage().startswith(f"SETTINGS by {ADMIN} - site name") for r in caplog.records)


def test_nothing_changed(admin, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    admin.post("/site_settings", data=form())
    assert "Nothing changed" in flashes(admin)
    assert not any("SETTINGS" in r.getMessage() for r in caplog.records)


def test_scale_buttons_on_by_default(admin):
    text = page(admin)
    assert 'id="scaling_on"' in text
    assert text.split('id="scaling_on"')[1].split(">")[0].strip().endswith("checked")


def test_turn_scale_buttons_off_and_on(admin, db, caplog, monkeypatch):
    monkeypatch.setattr(scaling, "available", lambda: True)   # so only the setting hides them
    caplog.set_level("INFO", logger="recipe_activity")
    admin.post("/site_settings", data=form(scaling_on=None))           # box unticked: not sent
    assert "Saved site settings" in flashes(admin)
    assert site_settings.load(db)["scaling_on"] is False
    recipe = admin.get(f"/view_recipe?recipe_id={CAKE}&scale=2").data.decode()
    assert "scale-controls" not in recipe and "(2×)" not in recipe     # plain recipe
    assert any(r.getMessage() == f"SETTINGS by {ADMIN} - scale buttons off" for r in caplog.records)

    admin.post("/site_settings", data=form())
    assert site_settings.load(db)["scaling_on"] is True
    assert any(r.getMessage() == f"SETTINGS by {ADMIN} - scale buttons on" for r in caplog.records)


def test_smart_scaling_on_by_default(admin):
    text = page(admin)
    assert text.split('id="smart_scaling_on"')[1].split(">")[0].strip().endswith("checked")


@pytest.mark.skipif(not scaling.available(), reason="recipe-scaler[nlp] not installed")
def test_turn_smart_scaling_off_and_on(admin, db, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    admin.get(f"/view_recipe?recipe_id={CAKE}&scale=2&mode=smart")      # Smart remembered
    admin.post("/site_settings", data=form(smart_scaling_on=None))
    assert site_settings.load(db)["smart_scaling_on"] is False
    assert any(r.getMessage() == f"SETTINGS by {ADMIN} - Smart scaling off" for r in caplog.records)
    recipe = admin.get(f"/view_recipe?recipe_id={CAKE}&scale=2&mode=smart").data.decode()
    assert "(2×)" in recipe                          # scaled, Exact
    assert "smart)" not in recipe and "Exact</a>" not in recipe and "Smart</a>" not in recipe

    admin.post("/site_settings", data=form())
    recipe = admin.get(f"/view_recipe?recipe_id={CAKE}&scale=2").data.decode()
    assert "(2×, smart)" in recipe and "Smart</a>" in recipe      # remembered choice is back
    assert any(r.getMessage() == f"SETTINGS by {ADMIN} - Smart scaling on" for r in caplog.records)


def test_says_when_the_scaler_isnt_installed(admin, monkeypatch):
    monkeypatch.setattr(scaling, "available", lambda: False)
    assert "The recipe scaler isn't installed on this server" in page(admin)


@pytest.mark.parametrize("overrides, message", [
    ({"site_name": " "}, "Give your site a name"),
    ({"home_intro": "x" * 201}, "200 characters or fewer"),
])
def test_mistakes_are_refused(admin, db_path, overrides, message, db):
    before = site_settings.load(db)
    response = admin.post("/site_settings", data=form(**overrides))
    assert message in html.unescape(response.data.decode())
    assert site_settings.load(db) == before


def test_needs_csrf_token(admin, db_path, db):
    admin.post("/site_settings", data=form(site_name="Other", csrf_token="wrong"))
    assert site_settings.load(db)["site_name"] == "Jane's Kitchen"


def test_change_seen_by_every_worker(client, db_path, db):
    # saved by another copy of the site: the next page here shows it
    site_settings.save(db, site_name="Saved Elsewhere")
    assert "Saved Elsewhere" in client.get("/").data.decode()
