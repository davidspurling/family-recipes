"""
Shared test setup.

Every test gets its own SQLite database, built from database/schema.sql
and filled with a small, fixed set of users, recipes and tags (below). It's
built once per test run and copied for each test.
Tests never touch local_data/recipe.db or the live site.
"""
import hashlib
import json
import os
import shutil
import sqlite3
import sys

import pytest
from flask.testing import FlaskClient

# The app imports helpers/ (and config.py) from the site folder,
# exactly as on the server, so run from the project root.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(PROJECT_ROOT)
sys.path.insert(0, PROJECT_ROOT)

# Give the tests their own data folder (activity log, secret key),
# whatever settings the PC running them has
import tempfile  # noqa: E402
for _var in ["RECIPE_DB", "RECIPE_LOG_DIR", "RECIPE_COOKBOOK", "RECIPE_SECRET_KEY_FILE", "RECIPE_SETTINGS",
             "RECIPE_ICON_DIR", "RECIPE_IMAGE_DIR", "SECRET_KEY"]:
    os.environ.pop(_var, None)
os.environ["RECIPE_DATA_DIR"] = tempfile.mkdtemp(prefix="recipe_test_data_")

import config  # noqa: E402
import app as app_module  # noqa: E402
from helpers import import_recipe as import_module  # noqa: E402
from helpers import db_setup  # noqa: E402


# ---------------------------------------------------------------- test data
PASSWORD = "Secret123"

ADMIN = "admin@example.com"
ALICE = "alice@example.com"   # regular user, author of the cake
BOB = "bob@example.com"       # regular user, author of the soup

USERS = [
    # email, name, role
    (ADMIN, "Admin Person", "admin"),
    (ALICE, "Alice", "write"),
    (BOB, "Bob", "write"),
]

CAKE = "recipe-cake"
SOUP = "recipe-soup"
BREAD = "recipe-bread"

RECIPES = {
    CAKE: {
        "name": "Chocolate Cake", "recipeCategory": "Desserts", "author": ALICE,
        "dateCreated": "2026-01-01 10:00:00",
        "recipeIngredient": ["2 cups flour", "1 cup cocoa powder"],
        "recipeInstruction": ["Mix everything.", "Bake for 30 minutes."],
    },
    SOUP: {
        "name": "Chicken Soup", "recipeCategory": "Soups", "author": BOB,
        "dateCreated": "2026-03-01 10:00:00",
        "recipeIngredient": ["1 whole chicken", "2 carrots"],
        "recipeInstruction": ["Simmer gently for two hours."],
    },
    BREAD: {
        "name": "Garlic Bread", "recipeCategory": "Breads And Rolls", "author": ADMIN,
        "dateCreated": "2026-02-01 10:00:00",
        "recipeIngredient": ["1 baguette", "3 cloves garlic"],
        "recipeInstruction": ["Spread butter and garlic.", "Toast."],
    },
}

VIEWS = {SOUP: 10, BREAD: 7, CAKE: 3}

TAGS = [("quick", "badge-success"), ("holiday", "badge-danger"), ("italian", "badge-warning")]
RECIPE_TAGS = [(SOUP, "quick"), (BREAD, "italian")]


def md5(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def full_recipe(recipe_id, fields):
    with open(config.NEW_RECIPE_TEMPLATE) as f:
        recipe = json.load(f)
    recipe.update(fields)
    recipe["uuid"] = recipe_id
    return recipe


# ---------------------------------------------------------------- fixtures
@pytest.fixture(autouse=True)
def starting_site_name(monkeypatch):
    """Every test's new database starts as "Jane's Kitchen"."""
    monkeypatch.setattr(config, "STARTING_SITE_NAME", "Jane's Kitchen")


@pytest.fixture(scope="session")
def starting_db(tmp_path_factory):
    """The test database, built once per test run (building one takes far
    longer than copying it). Each test gets its own copy - see db_path."""
    path = str(tmp_path_factory.mktemp("starting_db") / "test_recipe.db")
    usual_name = config.STARTING_SITE_NAME
    config.STARTING_SITE_NAME = "Jane's Kitchen"
    try:
        db_setup.init_db(path)                   # exactly as a new install
    finally:
        config.STARTING_SITE_NAME = usual_name
    con = sqlite3.connect(path)
    for email, name, role in USERS:
        con.execute("INSERT INTO users VALUES (?, ?, ?, ?, ?)",
                    (email, name, role, md5(PASSWORD), "true"))
    for recipe_id, fields in RECIPES.items():
        con.execute("INSERT INTO recipe_tbl VALUES (?, ?)",
                    (recipe_id, json.dumps(full_recipe(recipe_id, fields))))
    for recipe_id, views in VIEWS.items():
        con.execute("INSERT INTO recipe_views_tbl VALUES (?, ?)", (recipe_id, views))
    con.executemany("INSERT INTO tag_tbl VALUES (?, ?)", TAGS)
    con.executemany("INSERT INTO recipe_tags_tbl VALUES (?, ?)", RECIPE_TAGS)
    con.commit()
    con.close()
    return path


@pytest.fixture
def db_path(starting_db, tmp_path, monkeypatch):
    """A fresh database for one test (a copy of starting_db), wired into
    the app's config, with its own (empty) folder for recipe pictures."""
    path = str(tmp_path / "test_recipe.db")
    shutil.copyfile(starting_db, path)
    monkeypatch.setattr(config, "DB_PATH", path)
    monkeypatch.setattr(config, "RECIPE_IMAGE_DIR", str(tmp_path / "recipe_images"))
    return path


@pytest.fixture
def db(db_path):
    """Read the test database directly, to check what the app stored."""
    con = sqlite3.connect(db_path)
    yield con
    con.close()


CSRF = "test-csrf-token"


class FormClient(FlaskClient):
    """Posts forms the way a browser does: with the session's CSRF token,
    unless the test sets csrf_token itself (None = leave it out)."""
    def post(self, *args, data=None, **kwargs):
        if isinstance(data, dict):
            data = dict(data)
            if "csrf_token" not in data:
                with self.session_transaction() as s:
                    data["csrf_token"] = s.setdefault("csrf_token", CSRF)
            elif data["csrf_token"] is None:
                del data["csrf_token"]
        return super().post(*args, data=data, **kwargs)


@pytest.fixture
def client(db_path):
    app_module.app.config["TESTING"] = True
    app_module.app.test_client_class = FormClient
    return app_module.app.test_client()


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """Recipe URLs in tests resolve to a public address, without real DNS.
    Tests about blocked addresses override this."""
    monkeypatch.setattr(import_module, "_host_addresses", lambda host: ["93.184.216.34"])


def login_as(client, email):
    """Log in by setting the session directly (fast). Login itself is
    tested through the real form in test_login.py."""
    role = {e: r for e, _, r in USERS}[email]
    with client.session_transaction() as s:
        s["user_email"] = email
        s["user_role"] = role
        s["csrf_token"] = CSRF


def flashes(client):
    """Flash messages waiting to be shown, as plain text."""
    with client.session_transaction() as s:
        return [message for _, message in s.get("_flashes", [])]


def get_recipe(db, recipe_id):
    row = db.execute("SELECT recipe_json FROM recipe_tbl WHERE recipe_id = ?",
                     (recipe_id,)).fetchone()
    return json.loads(row[0]) if row else None
