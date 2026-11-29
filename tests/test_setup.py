"""
First run: the database is created automatically, and the first admin
account is made on the /setup page - which also sets the site name and
welcome line (into the database) and https (into settings.toml, picked up
without a restart, including hand edits).
"""
import html
import os
import sqlite3
import subprocess
import sys
import time
import tomllib

import pytest

import app as app_module
import config
from helpers import categories, db_setup, site_settings
from conftest import CAKE, PROJECT_ROOT, flashes, get_recipe


def tables(path):
    con = sqlite3.connect(path)
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'trigger')")}
    finally:
        con.close()


# ------------------------------------------------------------ the database
def test_new_database_has_everything(tmp_path):
    path = tmp_path / "sub" / "new.db"           # folder doesn't exist yet either
    db_setup.init_db(str(path))
    assert {"recipe_tbl", "recipe_history_tbl", "recipe_tags_tbl", "recipe_views_tbl", "tag_tbl",
            "users", "login_failures", "recipe_comments_tbl", "recipe_images_tbl",
            "recipe_history_tbl_trigger", "recipe_delete_trigger"} <= tables(str(path))


def test_running_it_on_an_existing_database_keeps_all_data(db, db_path):
    before = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ["recipe_tbl", "users", "tag_tbl", "recipe_tags_tbl", "recipe_views_tbl"]}
    db_setup.init_db(db_path)
    db_setup.init_db(db_path)                  # and again
    after = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in before}
    assert before == after and all(before.values())
    assert get_recipe(db, CAKE)["name"] == "Chocolate Cake"


def test_history_triggers_still_work_after_rerun(db, db_path):
    db_setup.init_db(db_path)
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.name', 'X') WHERE recipe_id = ?", (CAKE,))
    db.commit()
    assert db.execute("SELECT COUNT(*) FROM recipe_history_tbl").fetchone()[0] == 1   # not doubled


def test_schema_never_drops_anything():
    import re
    with open(db_setup.SCHEMA_FILE, encoding="utf-8") as f:
        sql = f.read()
    assert not re.search(r"\bDROP\s+(TABLE|INDEX|TRIGGER|VIEW)\b", sql, re.I)
    assert not re.search(r"\bDELETE\s+FROM\b", sql, re.I)
    assert not re.search(r"\bCREATE\s+(TABLE|INDEX|UNIQUE\s+INDEX|TRIGGER)\s+(?!IF\s+NOT\s+EXISTS)", sql, re.I)


# ------------------------------------------------------------ first admin
def use_settings():
    config._apply(config._load_settings(config.SETTINGS_FILE))
    config._settings_mtime = config._mtime(config.SETTINGS_FILE)
    app_module.apply_settings()


@pytest.fixture
def settings_file(monkeypatch, tmp_path):
    """A settings.toml of the test's own (not there yet)."""
    path = tmp_path / "settings.toml"
    monkeypatch.setattr(config, "SETTINGS_FILE", str(path))
    use_settings()
    yield path
    monkeypatch.undo()
    use_settings()                 # back to the test session's settings


@pytest.fixture
def empty_site(db, db_path, settings_file):
    db.execute("DELETE FROM users")
    db.commit()
    app_module._has_users.discard(db_path)
    yield db
    app_module._has_users.discard(db_path)


def setup_form(client, **overrides):
    data = {"site_name": "Our Recipes", "user_name": "Jane", "user_email": "jane@example.com",
            "password": "Kitchen123", "confirm_password": "Kitchen123"}
    data.update(overrides)
    return client.post("/setup", data=data)


@pytest.mark.parametrize("url", ["/", "/login", f"/view_recipe?recipe_id={CAKE}", "/users"])
def test_every_page_goes_to_setup_until_there_is_a_user(client, empty_site, url):
    assert client.get(url).location.endswith("/setup")


def test_home_screen_manifest_works_before_setup(client, empty_site):
    response = client.get("/site.webmanifest")
    assert response.status_code == 200
    assert response.json["name"] == "Jane's Kitchen"


def test_setup_page_shows(client, empty_site):
    page = client.get("/setup").data.decode()
    assert "Welcome to your recipe site" in page and 'name="csrf_token"' in page


def test_setup_creates_admin_and_logs_in(client, empty_site):
    response = setup_form(client)
    assert response.location.endswith("/")
    row = empty_site.execute("SELECT user_name, user_role, user_active FROM users "
                             "WHERE user_email = 'jane@example.com'").fetchone()
    assert row == ("Jane", "admin", "true")
    with client.session_transaction() as s:
        assert s["user_email"] == "jane@example.com" and s["user_role"] == "admin"
    assert client.get("/").status_code == 200         # site works normally now
    assert "navbarAdminDropdown" in client.get("/").data.decode()  # the Admin menu


def test_new_admin_can_log_in_again(client, empty_site):
    setup_form(client)
    client.get("/logout")
    client.post("/auth_user", data={"user_email": "jane@example.com", "password": "Kitchen123"})
    with client.session_transaction() as s:
        assert s.get("user_email") == "jane@example.com"


@pytest.mark.parametrize("overrides, message", [
    ({"user_name": "  "}, "Enter your name and email address"),
    ({"user_email": "not-an-email"}, "Enter your name and email address"),
    ({"password": "short", "confirm_password": "short"}, "Password must be at least 8 characters"),
    ({"confirm_password": "Different99"}, "Passwords don&#39;t match"),
])
def test_setup_checks_the_form(client, empty_site, overrides, message):
    response = setup_form(client, **overrides)
    assert response.status_code == 200
    assert message in response.data.decode()
    assert empty_site.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_form_keeps_what_was_typed(client, empty_site):
    page = setup_form(client, password="short", confirm_password="short").data.decode()
    assert 'value="Jane"' in page and 'value="jane@example.com"' in page


def test_setup_needs_csrf_token(client, empty_site):
    setup_form(client, csrf_token="wrong")
    assert empty_site.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_setup_closed_once_a_user_exists(client, db):
    # the normal test database already has users
    assert client.get("/setup").location.endswith("/")
    setup_form(client, user_email="intruder@example.com")
    assert db.execute("SELECT COUNT(*) FROM users WHERE user_email = 'intruder@example.com'").fetchone()[0] == 0


def test_second_setup_attempt_refused(client, empty_site):
    setup_form(client)
    client.get("/logout")
    app_module._has_users.discard(config.DB_PATH)       # as if another worker hadn't noticed yet
    setup_form(client, user_email="second@example.com")
    assert empty_site.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_setup_is_logged(client, empty_site, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    setup_form(client)
    assert any("ADDED    user jane@example.com" in r.getMessage() and "setup" in r.getMessage()
               for r in caplog.records)


# ------------------------------------------------------------ edit-history trigger
def update_triggers(path):
    con = sqlite3.connect(path)
    try:
        return [n for n, sql in con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'")
                if "AFTER UPDATE" in sql.upper()]
    finally:
        con.close()


def test_new_database_gets_exactly_one_edit_trigger(tmp_path):
    path = str(tmp_path / "new.db")
    db_setup.init_db(path)
    db_setup.init_db(path)
    assert update_triggers(path) == ["recipe_history_tbl_trigger"]


# ------------------------------------------------------------ user_roles (no longer used)
def test_new_database_has_no_user_roles_table(tmp_path):
    path = str(tmp_path / "new.db")
    db_setup.init_db(path)
    assert "user_roles" not in tables(path)


# ------------------------------------------------------------ site settings on the setup page
def saved(path):
    return tomllib.loads(path.read_text(encoding="utf-8"))


def in_db(db):
    return site_settings.load(db)


def users(db):
    return db.execute("SELECT COUNT(*) FROM users").fetchone()[0]


# ------------------------------------------------------------ the setup page
def test_setup_page_offers_site_settings(client, empty_site):
    page = html.unescape(client.get("/setup").data.decode())
    # the starting values (the tests' starting site name)
    assert 'name="site_name"' in page and 'value="Jane\'s Kitchen"' in page
    assert 'value="A collection of our family\'s recipes."' in page
    assert 'name="categories"' not in page and "Recipe Categories" in page   # the usual ones; changed later


def test_new_site_starts_with_the_usual_categories(client, empty_site, db_path, db):
    setup_form(client)
    assert categories.names(db) == config.STARTING_CATEGORIES


def test_setup_saves_site_settings(client, empty_site, settings_file, db_path, db):
    setup_form(client, site_name="  Grandma's   Kitchen ", home_intro="  Everything   Gran   taught us. ")
    values = in_db(db)
    assert values["site_name"] == "Grandma's Kitchen"
    assert values["home_intro"] == "Everything Gran taught us."
    assert saved(settings_file) == {"https": False}                   # the rest is in the database
    page = html.unescape(client.get("/").data.decode())
    assert 'class="navbar-brand" href="/">Grandma\'s Kitchen</a>' in page              # menu bar
    assert "<p>Everything Gran taught us.</p>" in page


def test_welcome_line_can_be_left_empty(client, empty_site, db_path, db):
    setup_form(client, home_intro="")
    assert in_db(db)["home_intro"] == ""
    page = html.unescape(client.get("/").data.decode())
    assert "<h1>Our Recipes</h1>\n              \n" in page   # the site name, and no empty paragraph


def test_unusual_site_names_are_saved_safely(client, empty_site, db_path, db):
    name = 'Gran\'s "Best" \\ Recipes \U0001f370 <b>'
    setup_form(client, site_name=name)
    assert in_db(db)["site_name"] == name
    assert "&lt;b&gt;" in client.get("/").data.decode()             # shown as text, not HTML


@pytest.mark.parametrize("overrides, message", [
    ({"site_name": "   "}, "Give your site a name"),
    ({"site_name": "x" * 61}, "60 characters or fewer"),
    ({"home_intro": "x" * 201}, "200 characters or fewer"),
])
def test_site_settings_are_checked(client, empty_site, settings_file, db_path, overrides, message, db):
    response = setup_form(client, **overrides)
    assert message in html.unescape(response.data.decode())
    assert users(empty_site) == 0
    assert not settings_file.exists()
    assert in_db(db)["site_name"] == "Jane's Kitchen"


def test_typed_settings_kept_after_a_mistake(client, empty_site):
    page = html.unescape(setup_form(client, site_name="Our Food", home_intro="Hello",
                                    password="short", confirm_password="short").data.decode())
    assert 'value="Our Food"' in page and 'value="Hello"' in page


# ------------------------------------------------------------ https
def test_https_is_detected(client, empty_site, settings_file):
    https = {"X-Forwarded-Proto": "https"}
    assert "This site uses https://" in client.get("/setup", headers=https).data.decode()
    client.post("/setup", headers=https, data={"site_name": "Ours", "user_name": "Jane",
                                               "user_email": "jane@example.com",
                                               "password": "Kitchen123", "confirm_password": "Kitchen123"})
    assert saved(settings_file)["https"] is True
    assert app_module.app.config["SESSION_COOKIE_SECURE"] is True


def test_plain_http_explained(client, empty_site, settings_file):
    assert "plain http://" in client.get("/setup").data.decode()
    setup_form(client)
    assert saved(settings_file)["https"] is False


def test_https_from_environment_is_left_alone(client, empty_site, settings_file, monkeypatch):
    monkeypatch.setenv("RECIPE_HTTPS", "0")
    page = client.get("/setup", headers={"X-Forwarded-Proto": "https"}).data.decode()
    assert "This site uses https://" not in page and "plain http://" not in page
    client.post("/setup", headers={"X-Forwarded-Proto": "https"},
                data={"site_name": "Ours", "user_name": "Jane", "user_email": "jane@example.com",
                      "password": "Kitchen123", "confirm_password": "Kitchen123"})
    assert not settings_file.exists()          # nothing to save: the host decides


def test_account_still_made_if_settings_file_cant_be_saved(client, empty_site, monkeypatch, tmp_path, db_path, db):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("")
    monkeypatch.setattr(config, "SETTINGS_FILE", str(blocker / "settings.toml"))
    setup_form(client, site_name="Still Saved")
    assert users(empty_site) == 1
    assert in_db(db)["site_name"] == "Still Saved"
    assert any("Couldn't save the https setting" in m for m in flashes(client))


# ------------------------------------------------------------ editing settings.toml by hand
def touch_later(path):
    later = time.time_ns() + 10**9                      # a surely-different modified time
    os.utime(path, ns=(later, later))


def test_hand_edits_are_picked_up_without_a_restart(client, settings_file):
    assert app_module.app.config["SESSION_COOKIE_SECURE"] is False
    settings_file.write_text("https = true\n", encoding="utf-8")
    client.get("/")
    assert config.HTTPS is True and app_module.app.config["SESSION_COOKIE_SECURE"] is True


def test_a_broken_hand_edit_keeps_the_old_settings(client, settings_file, caplog):
    settings_file.write_text('https = true\n', encoding="utf-8")
    client.get("/")
    settings_file.write_text('https = tru\n', encoding="utf-8")
    touch_later(settings_file)
    assert client.get("/").status_code == 200
    assert config.HTTPS is True
    assert "Settings not reloaded" in caplog.text


# ------------------------------------------------------------ a database it can't create
def test_site_wont_start_without_a_usable_database(tmp_path):
    # e.g. a folder the site can't write to: stop at once with a clear
    # message, rather than start and fail on every page
    blocker = tmp_path / "not_a_folder"
    blocker.write_text("a file where the database folder should be")
    env = dict(os.environ, RECIPE_DATA_DIR=str(tmp_path / "data"), RECIPE_DB=str(blocker / "recipe.db"))
    done = subprocess.run([sys.executable, "-c", "import app"], cwd=PROJECT_ROOT, env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode != 0
    assert "Couldn't set up the database at" in done.stderr
