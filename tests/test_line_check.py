"""Ingredient lines the parser may misread (helpers/line_check.py) and the
note after saving a recipe."""
import pytest

import app
from conftest import ALICE, CAKE, flashes, login_as
from helpers import line_check, scaling

needs_parser = pytest.mark.skipif(not scaling.available(), reason="recipe-scaler[nlp] not installed")


def problem(line):
    found = line_check.problems([line])
    if not found:
        return None
    return found[0][1]


def test_brackets_and_missing_amounts_need_no_parser():
    assert problem("4 chicken thighs (boneless, cut into 1") == "a bracket isn't closed - is the line cut off?"
    assert problem("teaspoon lemon zest") == 'no amount before "teaspoon"'
    assert problem("cup soy sauce") == 'no amount before "cup"'
    assert problem("Cups of love") == 'no amount before "Cups"'
    assert problem("***Frosting***") is None            # headings aren't checked
    assert line_check.problems(["", "  "]) == []


@needs_parser
@pytest.mark.parametrize("line, word", [
    ("1 cup paremesan", "paremesan"),
    ("1/4 rasins", "rasins"),
    ("1/2 lb thin speghetti", "speghetti"),
    ("2 cups mozzerella shredded", "mozzerella"),
])
def test_typos(line, word):
    assert problem(line) == f'check the spelling of "{word}"'


@needs_parser
@pytest.mark.parametrize("line", [
    "2 cups flour",
    "1 tsp Cholula hot sauce",          # a brand: close to no common word
    "salt, to taste",
    "2 (8 oz) pkgs cream cheese",
    "1 cup four cheese blend",          # an ordinary word
    "3 large eggs, beaten",
])
def test_good_lines(line):
    assert problem(line) is None


def test_the_note_lists_at_most_five():
    problems = [(f"line {n}", "trouble") for n in range(7)]
    note = app.line_check_note(problems)
    assert '"line 4": trouble' in note and '"line 5"' not in note
    assert note.endswith("(and 2 more)")
    assert app.line_check_note([]) is None


def save_cake(client, ingredients):
    return client.post("/save_recipe", data={
        "uuid": CAKE, "category": "Desserts", "recipe_name": "Chocolate Cake",
        "ingred[]": ingredients, "directions[]": ["Mix everything.", "Bake for 30 minutes."]})


def test_a_note_after_saving_a_new_problem(client):
    login_as(client, ALICE)
    save_cake(client, ["2 cups flour", "1 cup cocoa powder", "cup sugar"])
    notes = [message for message in flashes(client) if "may not scale" in message]
    assert len(notes) == 1
    assert '"cup sugar": no amount before "cup"' in notes[0]


def test_no_note_for_lines_already_there(client):
    login_as(client, ALICE)
    save_cake(client, ["2 cups flour", "1 cup cocoa powder", "cup sugar"])
    with client.session_transaction() as s:
        s.pop("_flashes", None)
    save_cake(client, ["3 cups flour", "1 cup cocoa powder", "cup sugar"])     # only the flour changed
    assert not [message for message in flashes(client) if "may not scale" in message]
