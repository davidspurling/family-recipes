"""scripts/check_ingredient_lines.py: the site-wide ingredient line check."""
import json
import os
import subprocess
import sys

import pytest

from conftest import CAKE, PROJECT_ROOT, SOUP
from helpers import scaling

SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "check_ingredient_lines.py")


def run(db_path, out_dir, *args):
    env = dict(os.environ, RECIPE_NUTRITION_DB=str(out_dir / "no-usda.sqlite"))     # nutrition part off
    return subprocess.run([sys.executable, SCRIPT, "--db", db_path, "--out", str(out_dir), *args],
                          capture_output=True, text=True, encoding="utf-8", env=env)


def set_lines(db, recipe_id, lines, modified):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.recipeIngredient', json(?), "
               "'$.dateModified', ?) WHERE recipe_id = ?", (json.dumps(lines), modified, recipe_id))
    db.commit()


def draft(out_dir):
    return json.loads((out_dir / "ingredient_fixes_draft.json").read_text(encoding="utf-8"))


def test_report_and_draft(db, db_path, tmp_path):
    set_lines(db, CAKE, ["2 cups flour", "cup sugar", "4 eggs (beaten"], "2026-06-01 10:00:00")
    result = run(db_path, tmp_path, "--all")
    assert result.returncode == 0, result.stderr
    assert "2 lines may be misread" in result.stdout
    report = (tmp_path / "ingredient_check.md").read_text(encoding="utf-8")
    assert '**Chocolate Cake**: `cup sugar` - no amount before "cup"' in report
    assert "Skipped: no USDA food file" in report
    assert draft(tmp_path) == [
        {"recipe_id": CAKE, "recipe": "Chocolate Cake", "old": "cup sugar", "new": "cup sugar",
         "why": 'no amount before "cup"'},
        {"recipe_id": CAKE, "recipe": "Chocolate Cake", "old": "4 eggs (beaten", "new": "4 eggs (beaten",
         "why": "a bracket isn't closed - is the line cut off?"},
    ]


def test_only_recipes_changed_since_the_last_check(db, db_path, tmp_path):
    set_lines(db, CAKE, ["cup sugar"], "2026-06-01 10:00:00")
    set_lines(db, SOUP, ["tsp salt"], "2026-09-01 10:00:00")
    (tmp_path / "ingredient_check_last.txt").write_text("2026-08-01\n", encoding="utf-8")
    run(db_path, tmp_path)
    assert [change["recipe"] for change in draft(tmp_path)] == ["Chicken Soup"]
    assert "added or changed since 2026-08-01" in (tmp_path / "ingredient_check.md").read_text(encoding="utf-8")


def test_mark_checked(db_path, tmp_path):
    result = run(db_path, tmp_path, "--mark-checked")
    assert result.returncode == 0, result.stderr
    assert len((tmp_path / "ingredient_check_last.txt").read_text(encoding="utf-8").strip()) == 10


@pytest.mark.skipif(not scaling.available(), reason="recipe-scaler[nlp] not installed")
def test_typos_are_found(db, db_path, tmp_path):
    set_lines(db, SOUP, ["1 whole chicken", "1 cup paremesan"], "2026-06-01 10:00:00")
    run(db_path, tmp_path, "--all")
    assert [change["why"] for change in draft(tmp_path)] == ['check the spelling of "paremesan"']


def test_the_database_is_not_changed(db, db_path, tmp_path):
    before = db.execute("SELECT recipe_json FROM recipe_tbl ORDER BY recipe_id").fetchall()
    run(db_path, tmp_path, "--all")
    assert db.execute("SELECT recipe_json FROM recipe_tbl ORDER BY recipe_id").fetchall() == before
