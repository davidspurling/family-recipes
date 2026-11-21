"""
Recipe history: the timeline of versions and the "what changed" page,
plus saves recording who made them and skipping saves that change nothing.
"""
import html as html_lib
import json
import re

from helpers import recipe_history
from conftest import ADMIN, ALICE, CAKE, flashes, get_recipe, login_as


def save(client, recipe_id=CAKE, name="Chocolate Cake", category="Desserts",
         ingredients=("2 cups flour", "1 cup cocoa powder"),
         instructions=("Mix everything.", "Bake for 30 minutes.")):
    return client.post("/save_recipe", data={
        "uuid": recipe_id, "category": category, "recipe_name": name,
        "ingred[]": list(ingredients), "directions[]": list(instructions),
    })


def history_rows(db, recipe_id=CAKE):
    return db.execute("SELECT COUNT(*) FROM recipe_history_tbl WHERE recipe_id = ?",
                      (recipe_id,)).fetchone()[0]


def text(html):
    """Page text with tags removed and spaces squeezed."""
    return html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)))


# ------------------------------------------------------------ saving
def test_save_records_who_made_it(client, db):
    login_as(client, ADMIN)
    save(client, ingredients=("3 cups flour", "1 cup cocoa powder"))
    assert get_recipe(db, CAKE)["modifiedBy"] == ADMIN
    assert get_recipe(db, CAKE)["author"] == ALICE


def test_save_with_no_changes_adds_no_version(client, db, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    login_as(client, ALICE)
    before = get_recipe(db, CAKE)
    response = save(client)   # same as the seeded cake
    assert response.location.endswith(f"/view_recipe?recipe_id={CAKE}")
    assert history_rows(db) == 0
    assert get_recipe(db, CAKE) == before
    assert not [r for r in caplog.records if r.name == "recipe_activity"]


# ------------------------------------------------------------ access
def test_history_needs_login(client):
    assert client.get(f"/recipe_history?recipe_id={CAKE}").location.endswith("/login")
    assert client.get(f"/recipe_diff?recipe_id={CAKE}").location.endswith("/login")


def test_any_logged_in_user_can_see_history(client):
    login_as(client, ALICE)
    assert client.get("/recipe_history?recipe_id=recipe-soup").status_code == 200


def history_link_shown(client):
    return "recipe_history" in client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()


def test_history_link_only_when_there_is_an_earlier_version(client):
    login_as(client, ALICE)
    assert not history_link_shown(client)          # never edited
    save(client)                                   # saved with no changes
    assert not history_link_shown(client)
    save(client, name="Fudge Cake")                # a real change
    assert history_link_shown(client)


def test_history_link_hidden_when_logged_out(client):
    login_as(client, ALICE)
    save(client, name="Fudge Cake")
    client.get("/logout")
    assert not history_link_shown(client)


def test_missing_recipe(client):
    login_as(client, ALICE)
    assert client.get("/recipe_history?recipe_id=nope").location.endswith("/")
    assert "Recipe not found" in flashes(client)
    assert client.get("/recipe_diff?recipe_id=nope").location.endswith("/")


# ------------------------------------------------------------ timeline
def test_timeline_newest_first_with_summaries(client):
    login_as(client, ALICE)
    save(client, name="Fudge Cake")
    login_as(client, ADMIN)
    save(client, name="Fudge Cake", ingredients=("2 cups flour", "1 cup cocoa powder", "2 eggs"))

    page = text(client.get(f"/recipe_history?recipe_id={CAKE}").data.decode())
    v3, v2, v1 = page.index("Version 3"), page.index("Version 2"), page.index("Version 1")
    assert v3 < v2 < v1
    assert "Current" in page[v3:v2]
    assert "Admin Person" in page[v3:v2] and "1 ingredient added" in page[v3:v2]
    assert "Alice" in page[v2:v1] and 'Renamed from "Chocolate Cake"' in page[v2:v1]
    assert "Earliest version on record" in page[v1:]


# ------------------------------------------------------------ what changed
def test_diff_page_shows_added_removed_and_changed_lines(client):
    login_as(client, ALICE)
    save(client, ingredients=("2 cups flour", "1/2 cup cocoa powder", "1 tsp salt"),
         instructions=("Bake for 30 minutes.",))
    html = client.get(f"/recipe_diff?recipe_id={CAKE}&version=2").data.decode()
    assert re.search(r'class="diff-same">\s*2 cups flour', html)
    assert re.search(r'class="diff-changed">.*?word-removed">1<.*?word-added">1/2<', html, re.S)
    assert re.search(r'class="diff-added">\s*1 tsp salt', html)
    assert re.search(r'class="diff-removed">\s*Mix everything.', html)


def test_diff_version_number_is_kept_in_range(client):
    login_as(client, ALICE)
    for version in ["0", "99", "abc", ""]:
        assert client.get(f"/recipe_diff?recipe_id={CAKE}&version={version}").status_code == 200


def test_first_version_shows_whole_recipe(client):
    login_as(client, ALICE)
    page = text(client.get(f"/recipe_diff?recipe_id={CAKE}&version=1").data.decode())
    assert "earliest on record" in page
    assert "2 cups flour" in page and "Bake for 30 minutes." in page


# ------------------------------------------------------------ the helper itself
def recipe(**fields):
    base = {"name": "Toast", "recipeCategory": "Breakfast", "author": "a@example.com",
            "recipeIngredient": ["bread"], "recipeInstruction": ["Toast it."]}
    base.update(fields)
    return base


def rows(*recipes):
    return [(json.dumps(r), f"2026-01-0{i + 1} 12:00:00") for i, r in enumerate(recipes)]


def test_saves_with_no_change_are_merged():
    versions = recipe_history.build_versions(
        rows(recipe(), recipe(dateModified="x"), recipe(name="Better Toast")), recipe(name="Better Toast"))
    assert [v["recipe"]["name"] for v in versions] == ["Toast", "Better Toast"]
    assert versions[-1]["is_current"]


def test_old_name_to_email_author_switch_is_not_a_change():
    old, new = recipe(author="Jane Smith"), recipe(author="jane@example.com")
    assert recipe_history.same_content(old, new)
    assert recipe_history.summary(old, recipe(author="jane@example.com", name="Jam Toast")) \
        == 'Renamed from "Toast"'


def test_real_author_change_is_shown():
    assert recipe_history.summary(recipe(author=None), recipe()) == "Author changed"
    assert recipe_history.summary(recipe(author="b@example.com"), recipe()) == "Author changed"


def test_when_saved_falls_back_to_archive_time():
    versions = recipe_history.build_versions(
        rows(recipe(dateCreated="2025-05-05 10:00:00"), recipe(name="Jam Toast")),
        recipe(name="Jam Toast", dateModified="2026-02-02 08:00:00"))
    assert [v["saved_at"] for v in versions] == ["2025-05-05 10:00:00", "2026-01-01 12:00:00"]
