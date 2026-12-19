#!/usr/bin/env python3
"""
Check recipes' ingredient lines for things scaling and nutrition misread:
typos, missing amounts, lines cut off (helpers/line_check.py), and, with
the USDA food file, lines the nutrition estimate can't count. Runs on a PC
against a downloaded copy of the database (windows/get_live_db.bat).

   python scripts/check_ingredient_lines.py
   python scripts/check_ingredient_lines.py --all
   python scripts/check_ingredient_lines.py --mark-checked

Only recipes added or changed since the last check, unless --all.
--mark-checked records today as the last check (do it once the fixes are
made). Writes, in the output folder (default local_data, never in git):

   ingredient_check.md           the report
   ingredient_fixes_draft.json   each line that may be misread as a change
                                 for scripts/fix_ingredient_lines.py, with
                                 the new line still the old one: edit the
                                 ones to fix, leave or delete the rest. Add
                                 not-counted lines that are recipe errors
                                 ("1/2 paprika") by hand.
   ingredient_check_last.txt     the date of the last check

Read only: it never changes the database.
"""
import argparse
import datetime
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)   # the site folder
import config  # noqa: E402
from helpers import db_setup, line_check, nutrition  # noqa: E402

LAST_CHECK_FILE = "ingredient_check_last.txt"
# Not-counted reasons left out of the report: nothing to fix ("salt, to taste")
EXPECTED_REASONS = ("no amount",)


def last_check(out_dir):
    """The date of the last check ("2026-12-19"), or None."""
    path = os.path.join(out_dir, LAST_CHECK_FILE)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read().strip() or None


def changed_since(recipe, since):
    """True if the recipe was added or changed on or after the date."""
    if since is None:
        return True
    newest = max(str(recipe.get("dateCreated") or ""), str(recipe.get("dateModified") or ""))
    return newest[:10] >= since


def fixes_connection(con):
    """A connection with the nutrition fix tables: the database's own, or an
    empty set when its copy is older than those tables."""
    tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if {"nutrition_food_tbl", "nutrition_size_tbl", "nutrition_label_tbl"} <= tables:
        return con
    empty = sqlite3.connect(":memory:")
    with open(db_setup.SCHEMA_FILE, encoding="utf-8") as f:
        empty.executescript(f.read())
    return empty


def check(con, since, with_nutrition):
    """(recipes checked, [(recipe, line, problem)], [(recipe, line, reason, food)])."""
    flagged = []
    not_counted = []
    checked = 0
    fixes_con = None
    if with_nutrition:
        fixes_con = fixes_connection(con)
    for recipe_id, recipe_json in con.execute("SELECT recipe_id, recipe_json FROM recipe_tbl"):
        recipe = json.loads(recipe_json)
        recipe["uuid"] = recipe_id
        if not nutrition.for_recipe(recipe) or not changed_since(recipe, since):
            continue
        checked += 1
        for line, problem in line_check.problems(recipe.get("recipeIngredient") or []):
            flagged.append((recipe, line, problem))
        if with_nutrition:
            for line in nutrition.estimate(recipe, fixes_con)["not_counted"]:
                if line["reason"] not in EXPECTED_REASONS:
                    not_counted.append((recipe, line["text"], line["reason"], line["food"]))
    return checked, flagged, not_counted


def write_report(path, since, checked, flagged, not_counted, with_nutrition):
    scope = "all food recipes"
    if since:
        scope = f"food recipes added or changed since {since}"
    out = ["# Ingredient line check", "",
           f"{datetime.date.today()}: checked {checked} recipes ({scope}).", "",
           f"## Lines that may be misread ({len(flagged)})", "",
           "Typos, missing amounts, cut-off lines. Fix in the draft fixes file.", ""]
    for recipe, line, problem in sorted(flagged, key=lambda row: (row[0].get("name", ""), row[1])):
        out.append(f"- **{recipe.get('name')}**: `{line}` - {problem}")
    out += ["", f"## Not counted for nutrition ({len(not_counted)})", ""]
    if not with_nutrition:
        out.append("Skipped: no USDA food file (give --usda, or set RECIPE_NUTRITION_DB).")
    else:
        out += ["A missing unit (\"1/2 paprika\") or misspelled food is a recipe fix; a package or",
                "can with no weight, or a food USDA lacks, is a Set weight or Change on the",
                "nutrition page instead.", ""]
        for recipe, line, reason, food in sorted(not_counted, key=lambda row: (row[2], row[0].get("name", ""))):
            matched = ""
            if food:
                matched = f" ({food})"
            out.append(f"- **{recipe.get('name')}**: `{line}` - {reason}{matched}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def write_draft(path, flagged):
    """Each line that may be misread as a change, new = old, for editing."""
    draft = []
    for recipe, line, problem in flagged:
        draft.append({"recipe_id": recipe["uuid"], "recipe": recipe.get("name"), "old": line, "new": line,
                      "why": problem})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(draft, f, indent=1, ensure_ascii=False)
    return len(draft)


def main():
    parser = argparse.ArgumentParser(description="Check ingredient lines (read only).")
    parser.add_argument("--db", default=os.path.join(ROOT, "local_data", "recipe.db"), help="the database copy")
    parser.add_argument("--out", default=os.path.join(ROOT, "local_data"), help="folder for the report")
    parser.add_argument("--usda", help="the USDA food file (default: RECIPE_NUTRITION_DB)")
    parser.add_argument("--all", action="store_true", help="every recipe, not only those changed since the last check")
    parser.add_argument("--mark-checked", action="store_true", help="record today as the last check, then stop")
    args = parser.parse_args()

    if args.mark_checked:
        with open(os.path.join(args.out, LAST_CHECK_FILE), "w", encoding="utf-8") as f:
            f.write(str(datetime.date.today()) + "\n")
        print(f"Last check: {datetime.date.today()}")
        return
    if not os.path.isfile(args.db):
        sys.exit(f"No database at {args.db}")
    if args.usda:
        config.NUTRITION_DB = os.path.abspath(args.usda)
    with_nutrition = nutrition.available()

    since = None
    if not args.all:
        since = last_check(args.out)
    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        checked, flagged, not_counted = check(con, since, with_nutrition)
    finally:
        con.close()

    report = os.path.join(args.out, "ingredient_check.md")
    draft = os.path.join(args.out, "ingredient_fixes_draft.json")
    write_report(report, since, checked, flagged, not_counted, with_nutrition)
    drafted = write_draft(draft, flagged)
    print(f"Checked {checked} recipes: {len(flagged)} lines may be misread, {len(not_counted)} not counted.")
    print(f"Report: {report}")
    print(f"Draft fixes ({drafted} lines, new = old until edited): {draft}")
    if not with_nutrition:
        print("Nutrition skipped: no USDA food file (--usda or RECIPE_NUTRITION_DB).")


if __name__ == "__main__":
    main()
