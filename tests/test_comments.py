"""
Family story on a recipe, and comments.
"""
import html

import pytest

from helpers import cookbook, recipe_history
from conftest import ADMIN, ALICE, BOB, CAKE, SOUP, flashes, get_recipe, login_as


def page(client, recipe_id=CAKE):
    return html.unescape(client.get(f"/view_recipe?recipe_id={recipe_id}").data.decode())


def save(client, recipe_id=CAKE, **extra):
    data = {"uuid": recipe_id, "category": "Desserts", "recipe_name": "Chocolate Cake",
            "ingred[]": ["2 cups flour", "1 cup cocoa powder"],
            "directions[]": ["Mix everything.", "Bake for 30 minutes."]}
    data.update(extra)
    return client.post("/save_recipe", data=data)


def history_rows(db):
    return db.execute("SELECT COUNT(*) FROM recipe_history_tbl WHERE recipe_id = ?", (CAKE,)).fetchone()[0]


# ================================================================ family story
STORY = "From Grandma Jean, 1970s.\nEvery Christmas Eve - extra nutmeg!"


def test_story_saved_and_shown(client, db):
    login_as(client, ALICE)
    save(client, story="  " + STORY + " ")
    assert get_recipe(db, CAKE)["story"] == STORY
    assert f'<blockquote class="recipe-story">{STORY}</blockquote>' in page(client)


def test_no_separate_from_field(client, db):
    login_as(client, ALICE)
    save(client, story=STORY, origin="Grandma Jean")          # an old form field is ignored
    assert "origin" not in get_recipe(db, CAKE)
    edit = client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode()
    assert 'name="origin"' not in edit and 'name="story"' in edit


def test_editor_shows_existing_story(client):
    login_as(client, ALICE)
    save(client, story="A story")
    edit = html.unescape(client.get(f"/edit_recipe?recipe_id={CAKE}").data.decode())
    assert ">A story</textarea>" in edit


def test_story_is_escaped(client):
    login_as(client, ALICE)
    save(client, story="<script>alert(1)</script>")
    raw = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert "<script>alert(1)</script>" not in raw


def test_saving_old_recipe_without_story_is_not_a_change(client, db):
    login_as(client, ALICE)
    save(client, story="   ")
    assert history_rows(db) == 0
    assert "story" not in get_recipe(db, CAKE)


def test_clearing_story_removes_it(client, db):
    login_as(client, ALICE)
    save(client, story="Story")
    save(client, story="")
    assert "story" not in get_recipe(db, CAKE)


def test_story_length_limit(client, db):
    login_as(client, ALICE)
    save(client, story="y" * 9000)
    assert len(get_recipe(db, CAKE)["story"]) == 4000


def test_no_story_means_no_empty_box(client):
    login_as(client, ALICE)
    assert '<blockquote class="recipe-story">' not in page(client)


def test_history_shows_story_changes():
    old = {"name": "Cake", "recipeIngredient": [], "recipeInstruction": []}
    new = dict(old, story="Christmas")
    assert recipe_history.summary(old, new) == "Story changed"
    assert ("Story", "", "Christmas") in recipe_history.compare(old, new)["text"]


def test_cookbook_includes_story(db, db_path):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.story', 'Every Christmas Eve.') "
               "WHERE recipe_id = ?", (CAKE,))
    db.commit()
    cake = [r for s in cookbook.load_sections(db_path) for r in s["recipes"] if r["anchor"] == f"r-{CAKE}"][0]
    assert cake["story"] == "Every Christmas Eve." and "origin" not in cake
    assert cookbook.is_long([], [], "x\n" * 60)            # a very long story needs room
    assert not cookbook.is_long([], [], "short story")


# ================================================================ comments
def add(client, text, recipe_id=CAKE):
    return client.post("/add_comment", data={"recipe_id": recipe_id, "comment": text})


def comment_ids(db, recipe_id=CAKE):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'recipe_comments_tbl'").fetchone():
        return []      # table is created on first use
    return [r[0] for r in db.execute(
        "SELECT comment_id FROM recipe_comments_tbl WHERE recipe_id = ? ORDER BY comment_id", (recipe_id,))]


def test_add_comment_shows_name_and_text(client, db):
    login_as(client, BOB)
    response = add(client, "Half the sugar - still great!\nWill make again.")
    assert response.location.endswith(f"/view_recipe?recipe_id={CAKE}#comments")
    text = page(client)
    assert "Bob" in text and "Half the sugar - still great!\nWill make again." in text


def test_comments_in_order_with_count(client):
    login_as(client, BOB)
    add(client, "First")
    login_as(client, ALICE)
    add(client, "Second")
    add(client, "Third - just a note")
    text = page(client)
    assert text.index("First") < text.index("Second") < text.index("Third")
    assert "(3)" in text


def test_no_made_it_feature(client, db):
    login_as(client, BOB)
    add(client, "Nice")
    text = page(client)
    assert "made_it" not in text and "I made this" not in text and "Made it" not in text
    columns = [r[1] for r in db.execute("PRAGMA table_info(recipe_comments_tbl)")]
    assert columns == ["comment_id", "recipe_id", "user_email", "comment", "created_at", "edited_at"]


def test_comments_only_for_logged_in_family(client):
    login_as(client, BOB)
    add(client, "Family secret tweak")
    client.get("/logout")
    text = page(client)
    assert "Family secret tweak" not in text and "Add comment" not in text


def test_logged_out_cannot_comment(client, db):
    response = add(client, "Spam")
    assert response.location.endswith("/login")
    assert comment_ids(db) == []


def test_empty_or_missing_recipe_refused(client, db):
    login_as(client, BOB)
    add(client, "   ")
    assert "Write something before adding a comment" in flashes(client)
    add(client, "Hello", recipe_id="no-such-recipe")
    assert "Recipe not found" in flashes(client)
    assert comment_ids(db) == []


def test_comment_needs_csrf_token(client, db):
    login_as(client, BOB)
    client.post("/add_comment", data={"recipe_id": CAKE, "comment": "x", "csrf_token": "wrong"})
    assert "Form expired or invalid - please try again" in flashes(client)


def test_comment_length_limit(client, db):
    login_as(client, BOB)
    add(client, "z" * 5000)
    assert len(db.execute("SELECT comment FROM recipe_comments_tbl").fetchone()[0]) == 2000


def test_comment_is_escaped(client):
    login_as(client, BOB)
    add(client, "<b>bold</b>")
    assert "<b>bold</b>" not in client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()


def test_edit_own_comment(client, db):
    login_as(client, BOB)
    add(client, "Too salty")
    cid = comment_ids(db)[0]
    client.post("/edit_comment", data={"comment_id": cid, "comment": "Fine with less salt"})
    row = db.execute("SELECT comment, edited_at FROM recipe_comments_tbl").fetchone()
    assert row[0] == "Fine with less salt" and row[1]
    assert "edited" in page(client)


def test_cannot_edit_someone_elses_comment_even_admin(client, db):
    login_as(client, BOB)
    add(client, "Bob's words")
    cid = comment_ids(db)[0]
    for who in [ALICE, ADMIN]:
        login_as(client, who)
        client.post("/edit_comment", data={"comment_id": cid, "comment": "changed"})
        assert "You can only edit your own comments" in flashes(client)
    assert db.execute("SELECT comment FROM recipe_comments_tbl").fetchone()[0] == "Bob's words"


def test_edit_to_empty_refused(client, db):
    login_as(client, BOB)
    add(client, "Keep me")
    client.post("/edit_comment", data={"comment_id": comment_ids(db)[0], "comment": "  "})
    assert "A comment can't be empty - delete it instead" in flashes(client)


def test_delete_own_comment(client, db):
    login_as(client, BOB)
    add(client, "Oops")
    client.post("/delete_comment", data={"comment_id": comment_ids(db)[0]})
    assert comment_ids(db) == []


def test_admin_can_delete_any_comment_others_cannot(client, db):
    login_as(client, BOB)
    add(client, "Bob's comment")
    cid = comment_ids(db)[0]
    login_as(client, ALICE)
    client.post("/delete_comment", data={"comment_id": cid})
    assert comment_ids(db) == [cid]
    login_as(client, ADMIN)
    client.post("/delete_comment", data={"comment_id": cid})
    assert comment_ids(db) == []


@pytest.mark.parametrize("bad_id", ["", "abc", "999"])
def test_bad_comment_ids(client, db, bad_id):
    login_as(client, BOB)
    assert client.post("/delete_comment", data={"comment_id": bad_id}).status_code == 302
    assert client.post("/edit_comment", data={"comment_id": bad_id, "comment": "x"}).status_code == 302


def test_buttons_only_where_allowed(client, db):
    login_as(client, BOB)
    add(client, "Bob here")
    login_as(client, ALICE)
    text = page(client)
    assert "delete_comment" not in text and "edit_comment" not in text
    login_as(client, ADMIN)
    text = page(client)
    assert "delete_comment" in text and "edit_comment" not in text
    login_as(client, BOB)
    text = page(client)
    assert "delete_comment" in text and "edit_comment" in text


def test_comments_kept_when_recipe_deleted(client, db):
    login_as(client, ALICE)
    add(client, "Lovely")
    client.post("/delete_recipe", data={"recipe_id": CAKE})
    assert get_recipe(db, CAKE) is None
    assert len(comment_ids(db)) == 1


def test_comments_belong_to_their_recipe(client):
    login_as(client, BOB)
    add(client, "About the cake")
    assert "About the cake" not in page(client, SOUP)


def test_comments_logged(client, caplog, db):
    caplog.set_level("INFO", logger="recipe_activity")
    login_as(client, BOB)
    add(client, "Lovely")
    login_as(client, ADMIN)
    client.post("/delete_comment", data={"comment_id": comment_ids(db)[0]})
    lines = [r.getMessage() for r in caplog.records if r.name == "recipe_activity"]
    assert lines[0].startswith('COMMENT  "Chocolate Cake"') and lines[0].endswith(f"by {BOB} (author {ALICE})")
    assert lines[1].startswith('UNCOMMENT "Chocolate Cake"') and lines[1].endswith(f"written by {BOB}")
