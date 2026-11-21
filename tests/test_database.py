"""
The database: errors aren't hidden (a save that fails shows as an error,
never as "Saved" with the change quietly lost), each page uses one connection
and closes it, and the command-line password reset for a locked-out admin.
"""
import importlib.util
import os
import sqlite3
import sys

import pytest

from helpers.user_db import UserDB
from conftest import ADMIN, ALICE, CAKE, CSRF, PROJECT_ROOT, SOUP, flashes, get_recipe, login_as


def make_writes_fail(db, table):
    """Every change to this table fails, as if the disk were full."""
    for when in ("INSERT", "UPDATE", "DELETE"):
        db.execute(f"CREATE TRIGGER fail_{table}_{when.lower()} BEFORE {when} ON {table} "
                   "BEGIN SELECT RAISE(ABORT, 'database or disk is full'); END")
    db.commit()


def test_a_failed_save_is_an_error_not_saved(client, db):
    login_as(client, ALICE)
    make_writes_fail(db, "recipe_tbl")
    with pytest.raises(sqlite3.IntegrityError, match="disk is full"):    # an error page on the live site
        client.post("/save_recipe", data={"uuid": CAKE, "category": "Desserts",
                                          "recipe_name": "Cake v2", "ingred[]": ["x"], "directions[]": ["y"]})
    assert get_recipe(db, CAKE)["name"] == "Chocolate Cake"
    assert not any("Saved" in m for m in flashes(client))


def test_a_failed_tag_update_changes_nothing(client, db):
    login_as(client, ALICE)
    db.execute("INSERT INTO recipe_tags_tbl VALUES (?, 'holiday')", (CAKE,))
    db.execute("CREATE TRIGGER fail_tag_insert BEFORE INSERT ON recipe_tags_tbl "
               "BEGIN SELECT RAISE(ABORT, 'database or disk is full'); END")
    db.commit()
    with pytest.raises(sqlite3.IntegrityError):
        client.post("/update_tags", data={"recipe_id": CAKE, "selectedTags[]": ["quick"]})
    tags = [r[0] for r in db.execute("SELECT tag_name FROM recipe_tags_tbl WHERE recipe_id = ?", (CAKE,))]
    assert tags == ["holiday"]                     # not left with no tags at all


def test_the_same_tag_twice_is_fine(client, db):
    login_as(client, ALICE)
    client.post("/update_tags", data={"recipe_id": CAKE, "selectedTags[]": ["quick", "quick"]})
    tags = [r[0] for r in db.execute("SELECT tag_name FROM recipe_tags_tbl WHERE recipe_id = ?", (CAKE,))]
    assert tags == ["quick"]


def test_a_missing_recipe_is_still_just_not_found(client):
    login_as(client, ALICE)
    response = client.get("/view_recipe?recipe_id=no-such-recipe")
    assert response.status_code == 302


# ------------------------------------------------------------ scripts/reset_password.py
SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "reset_password.py")


def reset(db_path, email, *typed, monkeypatch, capsys):
    """Run the script as from the command line, typing these passwords.
    Returns (exit code, what it printed, what it printed as an error)."""
    spec = importlib.util.spec_from_file_location("reset_password", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    answers = iter(typed)
    monkeypatch.setattr(script.getpass, "getpass", lambda prompt="": next(answers))
    monkeypatch.setattr(sys, "argv", [SCRIPT, db_path, email])
    code = 0
    try:
        script.main()
    except SystemExit as e:
        code, message = (e.code, "") if isinstance(e.code, int) else (1, str(e.code))
        if message:
            print(message, file=sys.stderr)
    out = capsys.readouterr()
    return code, out.out, out.err


def can_log_in(db_path, email, password):
    con = sqlite3.connect(db_path)
    try:
        return UserDB(con).authenticate(email, password)
    finally:
        con.close()


def test_reset_password_from_the_command_line(db_path, monkeypatch, capsys):
    code, out, err = reset(db_path, ALICE, "NewKitchen9", "NewKitchen9", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 0, err
    assert "Password changed" in out
    assert can_log_in(db_path, ALICE, "NewKitchen9")


@pytest.mark.parametrize("typed, message", [
    (("short", "short"), "at least 8 characters"),
    (("NewKitchen9", "Different9"), "don't match"),
])
def test_reset_password_mistakes_change_nothing(db_path, typed, message, monkeypatch, capsys):
    code, out, err = reset(db_path, ALICE, *typed, monkeypatch=monkeypatch, capsys=capsys)
    assert code != 0 and message in err
    assert not can_log_in(db_path, ALICE, "NewKitchen9")


def test_reset_password_unknown_email_lists_the_users(db_path, monkeypatch, capsys):
    code, out, err = reset(db_path, "nobody@example.com", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 1
    assert ALICE in out and "Alice" in out


# ------------------------------------------------------------ one connection per page, closed after
@pytest.fixture
def connection_tracker(monkeypatch):
    """Count database connections opened and closed during a request."""
    real_connect = sqlite3.connect
    opened = []

    class TrackedConnection:
        def __init__(self, con):
            self._con = con
            self.closed = False
            opened.append(self)

        def close(self):
            self.closed = True
            self._con.close()

        def __enter__(self):                  # "with connection:" - one transaction
            self._con.__enter__()
            return self

        def __exit__(self, *exc):
            return self._con.__exit__(*exc)

        def __getattr__(self, name):
            return getattr(self._con, name)

        def __setattr__(self, name, value):
            if name in ("_con", "closed"):
                object.__setattr__(self, name, value)
            else:
                setattr(self._con, name, value)

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: TrackedConnection(real_connect(*a, **k)))
    return opened


@pytest.mark.parametrize("who, method, url, data", [
    (None, "get", "/", None),
    (None, "get", "/list_recipes?category=Desserts", None),
    (None, "get", "/list_recipes?tag_name=quick", None),
    (None, "post", "/list_recipes", {"search": "cake"}),          # was left open
    (None, "get", f"/view_recipe?recipe_id={CAKE}", None),
    (ALICE, "get", f"/edit_recipe?recipe_id={CAKE}", None),
    (ALICE, "post", "/save_recipe", {"uuid": CAKE, "category": "Desserts", "recipe_name": "x"}),
    (ALICE, "post", "/delete_recipe", {"recipe_id": SOUP, "csrf_token": CSRF}),  # refused
    (ALICE, "post", "/update_tags", {"recipe_id": CAKE, "selectedTags[]": ["quick"]}),
    (ADMIN, "get", "/tags", None),
    (ADMIN, "post", "/tags", {"create_tag": "t1", "tag_color": "badge-success", "csrf_token": CSRF}),
    (ADMIN, "post", "/tags", {"delete_tag": "quick", "csrf_token": CSRF}),
    (None, "post", "/auth_user", {"user_email": ALICE, "password": "wrong"}),
])
def test_a_page_uses_one_connection_and_closes_it(client, connection_tracker, who, method, url, data):
    if who:
        login_as(client, who)
    getattr(client, method)(url, data=data)
    assert connection_tracker, "expected the request to use the database"
    assert len(connection_tracker) == 1, f"opened {len(connection_tracker)} connections"
    left_open = [c for c in connection_tracker if not c.closed]
    assert not left_open, f"{len(left_open)} of {len(connection_tracker)} connections left open"
