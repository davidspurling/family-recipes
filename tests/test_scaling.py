"""Scale buttons on the recipe page (helpers/scaling.py)."""
import threading
import time

import pytest

from conftest import CAKE
from helpers import scaling

# The buttons need recipe-scaler[nlp]; the server may not have it yet
needs_scaler = pytest.mark.skipif(not scaling.available(), reason="recipe-scaler[nlp] not installed")


def line(text):
    return {"heading": False, "text": text}


def test_unknown_scale_values_mean_as_written():
    assert scaling.factor_from("2") == "2"
    assert scaling.factor_from(None) == "1"
    assert scaling.factor_from("7") == "1"
    assert scaling.factor_from("2; drop table") == "1"


def test_mode_comes_from_the_link_then_last_time_then_exact():
    assert scaling.mode_from("smart") == "smart"
    assert scaling.mode_from(None, remembered="smart") == "smart"
    assert scaling.mode_from("exact", remembered="smart") == "exact"
    assert scaling.mode_from("silly", remembered="nonsense") == "exact"


def test_baked_guess_reads_the_directions():
    assert scaling.is_baked([line("Preheat the oven to 350")])
    assert not scaling.is_baked([line("Simmer for an hour")])


@needs_scaler
def test_exact_and_smart_differ_only_for_seasonings():
    items = [line("1 tsp kosher salt"), line("2 cups flour")]
    exact = scaling.scale_items(items, "2", "exact")
    smart = scaling.scale_items(items, "2", "smart")
    assert exact[0]["text"] == "2 tsp kosher salt"
    assert smart[0]["text"] == "1 3/4 tsp kosher salt"
    assert exact[1]["text"] == smart[1]["text"] == "4 cups flour"
    assert smart[0]["notes"]                       # "taste and adjust"


@needs_scaler
def test_headings_are_left_alone():
    items = [{"heading": True, "text": "Frosting"}, line("1 cup sugar")]
    scaled = scaling.scale_items(items, "3", "exact")
    assert scaled[0] == {"heading": True, "text": "Frosting", "notes": []}
    assert scaled[1]["text"] == "3 cups sugar"


@needs_scaler
def test_a_line_that_breaks_the_parser_is_shown_as_written(monkeypatch):
    import recipe_scaler.adapters.ingredient_parser_nlp as adapter

    def broken(text):
        raise ValueError("parser trouble")
    monkeypatch.setattr(adapter, "parse", broken)
    scaled = scaling.scale_items([line("2 cups flour")], "2", "exact")
    assert scaled[0]["text"] == "2 cups flour"
    assert [note["text"] for note in scaled[0]["notes"]] == [scaling.NOT_SCALED_NOTE]
    assert scaled[0]["notes"][0]["icon"] == "fa-solid fa-circle-question"


@needs_scaler
def test_threads_parse_one_line_at_a_time(monkeypatch):
    # The live site runs several threads; the parser can't take two lines at once
    import recipe_scaler.adapters.ingredient_parser_nlp as adapter
    real_parse = adapter.parse
    busy = []
    most_at_once = []

    def slow_parse(text):
        busy.append(text)
        most_at_once.append(len(busy))
        time.sleep(0.02)
        busy.remove(text)
        return real_parse(text)
    monkeypatch.setattr(adapter, "parse", slow_parse)

    results = {}

    def scale(n):
        results[n] = scaling.scale_items([line(f"{n} cups flour")], "2", "exact")[0]["text"]
    threads = [threading.Thread(target=scale, args=(n,)) for n in range(1, 6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert max(most_at_once) == 1
    assert results == {n: f"{2 * n} cups flour" for n in range(1, 6)}


def test_notes_box_lists_each_note_once():
    salt = {"text": "taste", "icon": "a", "color": "teal"}
    time = {"text": "time", "icon": "b", "color": "gray-text"}
    items = [{"heading": True, "text": "Rub", "notes": []},
             {"heading": False, "text": "salt", "notes": [salt]},
             {"heading": False, "text": "pepper", "notes": [salt]}]
    assert scaling.notes_box(items, [time]) == [salt, time]


def test_a_note_without_an_icon_gets_the_info_icon():
    notes = scaling.with_icons(["Something new"], {})
    assert notes == [{"text": "Something new", "icon": "fa-solid fa-circle-info", "color": "teal"}]


@needs_scaler
def test_repeated_notes_are_written_once_on_the_page(client, db):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.recipeIngredient', "
               "json('[\"1 tsp salt\", \"1 tsp cinnamon\", \"2 cups flour\"]')) WHERE recipe_id = ?", (CAKE,))
    db.commit()
    page = client.get(f"/view_recipe?recipe_id={CAKE}&scale=2&mode=smart").data.decode()
    note = "Scaled less than the rest of the recipe: taste and adjust."
    assert page.count(f'title="{note}"') == 2         # an icon on each line
    assert page.count(f"</i> {note}</li>") == 1       # the words once


@needs_scaler
def test_recipe_page_scales_when_asked(client):
    page = client.get(f"/view_recipe?recipe_id={CAKE}&scale=2").data.decode()
    assert "4 cups flour" in page
    assert "Amounts in the directions aren&#39;t changed." in page
    assert "(2×)" in page
    # The saved recipe, as data for other sites, is never scaled
    assert '"2 cups flour"' in page


@needs_scaler
def test_recipe_page_as_written_by_default(client):
    page = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert "scale-controls" in page
    assert "<span>2 cups flour</span>" in page
    assert "Exact</a>" not in page                 # the choice only shows once scaled


@needs_scaler
def test_smart_or_exact_is_remembered(client):
    client.get(f"/view_recipe?recipe_id={CAKE}&scale=2&mode=smart")
    page = client.get(f"/view_recipe?recipe_id={CAKE}&scale=2").data.decode()
    assert "(2×, smart)" in page
    assert "mode=smart" in page


@needs_scaler
def test_scale_buttons_dont_add_to_browser_history(client):
    # They replace the address, so Back leaves the recipe at once
    page = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert 'history.replaceState(null, "", address)' in page
    assert "history.pushState" not in page


@needs_scaler
def test_scale_buttons_dont_reload_the_page(client):
    # A reload drops the "Keep screen on" lock, so only the ingredients column is swapped
    page = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert "showScaled(link.href)" in page
    assert "ingredients.innerHTML = html" in page


@needs_scaler
def test_only_the_ingredients_column_changes_with_the_scale(client):
    # The scale buttons swap nothing else: anything scaled outside that column would go stale
    def outside_ingredients(address):
        page = client.get(address).data.decode()
        before, rest = page.split('id="ingredients"')
        after = rest.split("<div class='col-sm-8'>")[1]
        return before, after

    as_written = outside_ingredients(f"/view_recipe?recipe_id={CAKE}")
    doubled = outside_ingredients(f"/view_recipe?recipe_id={CAKE}&scale=2&mode=smart")
    assert doubled == as_written


def test_no_buttons_without_the_scaler(client, monkeypatch):
    monkeypatch.setattr(scaling, "available", lambda: False)
    page = client.get(f"/view_recipe?recipe_id={CAKE}&scale=2").data.decode()
    assert "scale-controls" not in page
    assert "<span>2 cups flour</span>" in page


@needs_scaler
def test_scaled_lines_keep_the_site_spelling():
    # The parser doesn't know "pkg": it gets "package", and the scaled line comes back as pkgs and Tbsp
    items = [line("1 (8 oz) pkg cream cheese"), line("1 pkg bacon"), line("1 Tbsp butter")]
    scaled = [item["text"] for item in scaling.scale_items(items, "2", "exact")]
    assert scaled == ["2 pkgs (8 oz each) cream cheese", "2 pkgs bacon", "2 Tbsp butter"]
