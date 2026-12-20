"""scripts/check_nutrition_gaps.py: the nutrition estimate's gaps across every recipe."""
import os
import sqlite3
import subprocess
import sys

import pytest

import config
from conftest import PROJECT_ROOT, SOUP
from scripts import check_nutrition_gaps as gaps
from test_nutrition import needs_nutrition, usda_file  # noqa: F401 (a fixture)

SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "check_nutrition_gaps.py")


@pytest.mark.parametrize("name, food, wrong", [
    ("cornflakes", "Nuts, coconut meat, raw", True),
    ("bisquick mix", "Mixed salad greens, raw", True),
    ("cherry tomatoes", "Tomatoes, red, ripe, raw", False),       # "tomato" starts the same
    ("flour", "Flour, wheat, all-purpose", False),
    ("salt", "Salt, table, iodized", False),
    ("2 cups", "Pasta, dry", False),                               # nothing to compare in the name
    ("garlic", None, False),
])
def test_looks_wrong(name, food, wrong):
    assert gaps.looks_wrong(name, food) == wrong


@needs_nutrition
def test_scan_and_report(db, usda_file, tmp_path):  # noqa: F811 (the fixture)
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.recipeIngredient', "
               "json('[\"2 carrots\", \"1 whole chicken\", \"salt, to taste\"]')) WHERE recipe_id = ?", (SOUP,))
    db.commit()
    con = sqlite3.connect(config.DB_PATH)
    try:
        result = gaps.scan(con)
    finally:
        con.close()
    result["date"] = "2026-12-20"
    soup = [row for row in result["not_counted"] if row["recipe"] == "Chicken Soup"]
    assert [row["line"] for row in soup] == ["1 whole chicken"]
    assert result["no_amount"] >= 1                # "salt, to taste"
    assert result["counted"] + len(result["not_counted"]) == result["measured"]

    # A second run compares with the first
    previous = dict(result, counted=result["counted"] - 1, not_counted=result["not_counted"] + [
        {"recipe": "Chicken Soup", "line": "2 carrots"}], date="2026-12-01")
    path = tmp_path / "nutrition_gaps.md"
    gaps.write_report(path, result, previous)
    report = path.read_text(encoding="utf-8")
    assert "Before (2026-12-01)" in report
    assert "Newly counted: 1. Newly not counted: 0." in report
    assert "| whole chicken | 1 | Chicken, whole, raw |" in report


def test_stops_without_the_usda_file(db_path, tmp_path):
    env = dict(os.environ, RECIPE_NUTRITION_DB=str(tmp_path / "no-usda.sqlite"))
    result = subprocess.run([sys.executable, SCRIPT, "--db", db_path, "--out", str(tmp_path)],
                            capture_output=True, text=True, encoding="utf-8", env=env)
    assert result.returncode != 0
    assert "No nutrition estimate" in result.stderr
    assert not (tmp_path / "nutrition_gaps.json").exists()


def test_stops_without_the_database(tmp_path):
    result = subprocess.run([sys.executable, SCRIPT, "--db", str(tmp_path / "none.db"), "--out", str(tmp_path)],
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode != 0
    assert "No database" in result.stderr
