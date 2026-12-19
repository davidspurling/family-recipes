"""scripts/fix_ingredient_lines.py: change listed ingredient lines in bulk."""
import json
import os
import subprocess
import sys

from conftest import ADMIN, CAKE, PROJECT_ROOT, SOUP, get_recipe

SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "fix_ingredient_lines.py")


def run(db_path, tmp_path, fixes, *args):
    fixes_file = tmp_path / "fixes.json"
    fixes_file.write_text(json.dumps(fixes), encoding="utf-8")
    return subprocess.run([sys.executable, SCRIPT, db_path, str(fixes_file), *args],
                          capture_output=True, text=True, encoding="utf-8")


def history_count(db, recipe_id):
    return db.execute("SELECT COUNT(*) FROM recipe_history_tbl WHERE recipe_id = ?", (recipe_id,)).fetchone()[0]


COCOA = {"recipe_id": CAKE, "recipe": "Chocolate Cake", "old": "1 cup  cocoa powder",
         "new": "1 cup Dutch cocoa powder"}


def test_dry_run_shows_and_saves_nothing(db, db_path, tmp_path):
    result = run(db_path, tmp_path, [COCOA])
    assert result.returncode == 0, result.stderr
    assert "   - 1 cup cocoa powder\n   + 1 cup Dutch cocoa powder" in result.stdout
    assert "Dry run: 1 recipes would change" in result.stdout
    assert get_recipe(db, CAKE)["recipeIngredient"][1] == "1 cup cocoa powder"


def test_apply_saves_a_history_version(db, db_path, tmp_path):
    two_carrots = {"recipe_id": SOUP, "recipe": "Chicken Soup", "old": "2 carrots", "new": "2 medium carrots"}
    flour = {"recipe_id": CAKE, "recipe": "Chocolate Cake", "old": "2 cups flour", "new": "2 cups all-purpose flour"}
    result = run(db_path, tmp_path, [COCOA, two_carrots, flour], "--apply", "--by", ADMIN)
    assert result.returncode == 0, result.stderr
    assert "Saved 2 recipes; skipped 0." in result.stdout
    cake = get_recipe(db, CAKE)
    assert cake["recipeIngredient"] == ["2 cups all-purpose flour", "1 cup Dutch cocoa powder"]
    assert cake["modifiedBy"] == ADMIN
    assert history_count(db, CAKE) == 1          # one version per recipe, not per line
    assert get_recipe(db, SOUP)["recipeIngredient"] == ["1 whole chicken", "2 medium carrots"]


def test_new_lines_are_standardized(db, db_path, tmp_path):
    fix = {"recipe_id": SOUP, "recipe": "Chicken Soup", "old": "2 carrots", "new": "2 package baby carrots"}
    run(db_path, tmp_path, [fix], "--apply", "--by", ADMIN)
    assert get_recipe(db, SOUP)["recipeIngredient"][1] == "2 pkgs baby carrots"


def test_a_recipe_that_doesnt_fit_is_left_alone(db, db_path, tmp_path):
    wrong_line = {"recipe_id": CAKE, "recipe": "Chocolate Cake", "old": "3 eggs", "new": "3 large eggs"}
    wrong_name = {"recipe_id": SOUP, "recipe": "Bean Soup", "old": "2 carrots", "new": "2 medium carrots"}
    result = run(db_path, tmp_path, [COCOA, wrong_line, wrong_name], "--apply", "--by", ADMIN)
    assert result.returncode == 1
    assert 'SKIPPED Chocolate Cake: "3 eggs" is in its ingredients 0 times' in result.stdout
    assert 'SKIPPED Chicken Soup: the recipe is called "Chicken Soup", not "Bean Soup"' in result.stdout
    assert get_recipe(db, CAKE)["recipeIngredient"][1] == "1 cup cocoa powder"    # none of the cake's changes
    assert history_count(db, CAKE) == 0


def test_apply_needs_a_real_user(db, db_path, tmp_path):
    result = run(db_path, tmp_path, [COCOA], "--apply")
    assert result.returncode != 0 and "--apply needs --by" in result.stderr
    result = run(db_path, tmp_path, [COCOA], "--apply", "--by", "nobody@example.com")
    assert result.returncode != 0 and "No site user nobody@example.com" in result.stderr
    assert get_recipe(db, CAKE)["recipeIngredient"][1] == "1 cup cocoa powder"


def test_a_bad_fixes_file_stops_at_once(db_path, tmp_path):
    result = run(db_path, tmp_path, [{"recipe_id": CAKE, "old": "x", "new": "y"}])
    assert result.returncode != 0 and "change 1 has no 'recipe'" in result.stderr


def test_an_unchanged_line_does_nothing(db, db_path, tmp_path):
    same = {"recipe_id": SOUP, "recipe": "Chicken Soup", "old": "2 carrots", "new": "2 carrots"}
    result = run(db_path, tmp_path, [same], "--apply", "--by", ADMIN)
    assert result.returncode == 0, result.stderr
    assert "Saved 0 recipes; skipped 0." in result.stdout
    assert history_count(db, SOUP) == 0
