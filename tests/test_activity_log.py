"""
Activity log: a line for every recipe added, edited or deleted, naming who
did it - and nothing logged for changes that were refused.
"""
import logging

import pytest

import app as app_module
import config
from conftest import ADMIN, ALICE, BOB, CAKE, CSRF, SOUP, login_as


@pytest.fixture
def activity(caplog):
    caplog.set_level(logging.INFO, logger="recipe_activity")
    return lambda: [r.getMessage() for r in caplog.records if r.name == "recipe_activity"]


def save(client, recipe_id, name, category="Desserts"):
    return client.post("/save_recipe", data={
        "uuid": recipe_id, "category": category, "recipe_name": name,
        "ingred[]": ["1 egg"], "directions[]": ["Cook."],
    })


def test_adding_a_recipe_is_logged(client, activity):
    login_as(client, ALICE)
    save(client, "recipe-new", "Fruit Salad")
    assert activity() == [f'ADDED    "Fruit Salad" (recipe-new) by {ALICE}']


def test_editing_own_recipe_is_logged(client, activity):
    login_as(client, ALICE)
    save(client, CAKE, "Chocolate Cake")
    assert activity() == [f'EDITED   "Chocolate Cake" ({CAKE}) by {ALICE}']


def test_rename_shows_old_name(client, activity):
    login_as(client, ALICE)
    save(client, CAKE, "Fudge Cake")
    assert activity() == [f'EDITED   "Fudge Cake" ({CAKE}) by {ALICE} - renamed from "Chocolate Cake"']


def test_admin_edit_names_the_author(client, activity):
    login_as(client, ADMIN)
    save(client, SOUP, "Chicken Soup", "Soups")
    assert activity() == [f'EDITED   "Chicken Soup" ({SOUP}) by {ADMIN} (author {BOB})']


def test_delete_is_logged(client, activity):
    login_as(client, ALICE)
    client.post("/delete_recipe", data={"recipe_id": CAKE, "csrf_token": CSRF})
    assert activity() == [f'DELETED  "Chocolate Cake" ({CAKE}) by {ALICE}']


def test_refused_changes_are_not_logged(client, activity):
    login_as(client, BOB)
    save(client, CAKE, "Bob's Cake")                                         # not the author
    client.post("/delete_recipe", data={"recipe_id": CAKE, "csrf_token": CSRF})
    client.post("/delete_recipe", data={"recipe_id": SOUP, "csrf_token": "wrong"})
    assert activity() == []


def test_log_is_written_to_the_configured_file(client):
    login_as(client, ALICE)
    save(client, "recipe-file-check", "File Check Pie")
    for handler in app_module.activity_log.handlers:
        handler.flush()
    with open(config.ACTIVITY_LOG, encoding="utf-8") as f:
        assert '"File Check Pie" (recipe-file-check)' in f.read()


def test_typed_line_breaks_cant_fake_log_lines(client, activity):
    login_as(client, ALICE)
    save(client, CAKE, 'Cake\n2026-11-15 10:00:00  DELETED  "Everything" by admin@example.com')
    entry = activity()[-1]
    assert "\n" not in entry and 'Cake 2026-11-15 10:00:00  DELETED' in entry
