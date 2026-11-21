"""
Printable recipe cards.
"""
import html
import json

from conftest import ALICE, CAKE, SOUP, flashes, login_as


def card(client, recipe_id=CAKE):
    response = client.get(f"/recipe_card?recipe_id={recipe_id}")
    return response, html.unescape(response.data.decode())


def test_card_shows_the_recipe(client):
    response, text = card(client)
    assert response.status_code == 200
    assert "<h1>Chocolate Cake</h1>" in text
    assert "2 cups flour" in text and "Bake for 30 minutes." in text


def test_anyone_can_print_a_card(client):
    # recipes are public, so their cards are too
    response, _ = card(client)
    assert response.status_code == 200


def test_from_the_kitchen_of_starts_as_the_author(client):
    _, text = card(client)
    assert 'id="kitchen" maxlength="60" value="Alice"' in text
    _, text = card(client, SOUP)
    assert 'value="Bob"' in text


def test_unknown_author_email_left_blank(client, db):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.author', 'gone@example.com') "
               "WHERE recipe_id = ?", (CAKE,))
    db.commit()
    _, text = card(client)
    assert 'id="kitchen" maxlength="60" value=""' in text


def test_story_on_the_card(client):
    login_as(client, ALICE)
    client.post("/save_recipe", data={"uuid": CAKE, "category": "Desserts", "recipe_name": "Chocolate Cake",
                                      "ingred[]": ["2 cups flour"], "directions[]": ["Bake."],
                                      "story": "From Grandma Jean."})
    _, text = card(client)
    assert '<p class="story">From Grandma Jean.</p>' in text


def test_headings_on_the_card(client, db):
    recipe = json.loads(db.execute("SELECT recipe_json FROM recipe_tbl WHERE recipe_id = ?", (CAKE,)).fetchone()[0])
    recipe["recipeIngredient"] = ["***Frosting***", "1 cup sugar"]
    recipe["recipeInstruction"] = ["Mix.", "***Frosting***", "Whip."]
    db.execute("UPDATE recipe_tbl SET recipe_json = ? WHERE recipe_id = ?", (json.dumps(recipe), CAKE))
    db.commit()
    _, text = card(client)
    assert text.count('<li class="heading">Frosting</li>') == 2


def test_card_is_escaped(client, db):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.name', '<b>Cake</b>') "
               "WHERE recipe_id = ?", (CAKE,))
    db.commit()
    raw = client.get(f"/recipe_card?recipe_id={CAKE}").data.decode()
    assert "<b>Cake</b>" not in raw


def test_card_has_sizes_note_and_icon(client):
    _, text = card(client)
    for size in ['value="4x6"', 'value="5x7"', 'value="letter"']:
        assert size in text
    assert 'id="note"' in text
    assert '<svg class="corner"' in text and 'fill="#000"' not in text      # no black square on the card
    assert "@page" in text


def test_card_uses_the_sites_own_icon(client, monkeypatch, tmp_path):
    import config
    for name in config.ICON_FILES:
        (tmp_path / name).write_text("")
    (tmp_path / "icon.svg").write_text(
        '<svg viewBox="0 0 10 10"><rect width="10" height="10" fill="#000"/><path id="own-icon" fill="#fff"/></svg>')
    monkeypatch.setattr(config, "ICON_DIR", str(tmp_path))
    _, text = card(client)
    assert 'id="own-icon" fill="currentColor"' in text      # its white parts in the card's ink color
    assert 'fill="#000"' not in text


def test_missing_recipe(client):
    response, _ = card(client, "no-such-recipe")
    assert response.location.endswith("/")
    assert "Recipe not found" in flashes(client)


def test_recipe_page_links_to_the_card(client):
    page = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert f"/recipe_card?recipe_id={CAKE}" in page
