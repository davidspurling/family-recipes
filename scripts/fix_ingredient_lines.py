#!/usr/bin/env python3
"""
Change listed ingredient lines in many recipes at once - typos and
missing units that stop scaling and nutrition from reading a line.

   python3 scripts/fix_ingredient_lines.py /path/to/recipe.db fixes.json
   python3 scripts/fix_ingredient_lines.py /path/to/recipe.db fixes.json --apply --by someone@example.com

The first form is a dry run: it shows every change and saves nothing.
--apply saves them, as if the person named by --by (a site user) had edited
each recipe: one new history version per recipe, which the recipe's
History page can show and undo.

fixes.json is a list of changes, one per line:

   [{"recipe_id": "...", "recipe": "Rice Pudding",
     "old": "1/4 rasins", "new": "1/4 cup raisins"}, ...]

"recipe" must be the recipe's name (a check that the id is the right one).
"old" must be in that recipe's ingredients exactly once (spaces between
words don't matter). The new line is standardized as a save would
(helpers/ingredient_lines.py). A recipe with any change that doesn't fit is
left alone, and reported; the others still change. A change whose new line
is the old one (an entry left as drafted by check_ingredient_lines.py)
does nothing, and a recipe with nothing to change gets no new version.
"""
import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the site folder
from helpers import ingredient_lines, recipe_lines  # noqa: E402
from helpers.recipe_db import RecipeDB  # noqa: E402
from helpers.user_db import UserDB  # noqa: E402


class FixError(Exception):
    """A change that doesn't fit its recipe."""


def same_words(a, b):
    return re.sub(r"\s+", " ", a).strip() == re.sub(r"\s+", " ", b).strip()


def load_fixes(path):
    """The changes in the fixes file, grouped by recipe id, in file order."""
    with open(path, encoding="utf-8") as f:
        fixes = json.load(f)
    if not isinstance(fixes, list):
        sys.exit(f"{path}: expected a list of changes")
    by_recipe = {}
    for number, fix in enumerate(fixes, start=1):
        for key in ("recipe_id", "recipe", "old", "new"):
            if not isinstance(fix, dict) or not str(fix.get(key) or "").strip():
                sys.exit(f"{path}: change {number} has no {key!r}")
        by_recipe.setdefault(fix["recipe_id"], []).append(fix)
    return by_recipe


def fixed_ingredients(recipe, fixes):
    """The recipe's ingredient lines with the changes made, or FixError."""
    lines = list(recipe.get("recipeIngredient") or [])
    for fix in fixes:
        if not same_words(recipe.get("name", ""), fix["recipe"]):
            raise FixError(f'the recipe is called "{recipe.get("name")}", not "{fix["recipe"]}"')
        found = []
        for index, line in enumerate(lines):
            if not recipe_lines.is_heading(str(line)) and same_words(str(line), fix["old"]):
                found.append(index)
        if len(found) != 1:
            raise FixError(f'"{fix["old"]}" is in its ingredients {len(found)} times, not once')
        lines[found[0]] = ingredient_lines.standardize(fix["new"].strip())
    return lines


def main():
    parser = argparse.ArgumentParser(description="Change listed ingredient lines (a dry run unless --apply).")
    parser.add_argument("db", help="the site's recipe.db")
    parser.add_argument("fixes", help="the changes, as JSON (see the top of this script)")
    parser.add_argument("--apply", action="store_true", help="save the changes (otherwise only show them)")
    parser.add_argument("--by", help="the site user the changes are saved as (needed with --apply)")
    args = parser.parse_args()
    if not os.path.isfile(args.db):
        sys.exit(f"No database at {args.db}")
    by_recipe = load_fixes(args.fixes)

    con = sqlite3.connect(args.db)
    try:
        if args.apply:
            if not args.by:
                sys.exit("--apply needs --by: the site user the changes are saved as")
            if UserDB(con).get_user(args.by) is None:
                sys.exit(f"No site user {args.by} - nothing changed")
        recipes = RecipeDB(con)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        changed = 0
        skipped = 0
        for recipe_id, fixes in by_recipe.items():
            recipe = recipes.get_recipe_by_id(recipe_id)
            if recipe is None:
                print(f"SKIPPED {fixes[0]['recipe']}: no recipe with id {recipe_id}")
                skipped += 1
                continue
            try:
                new_lines = fixed_ingredients(recipe, fixes)
            except FixError as e:
                print(f"SKIPPED {recipe.get('name')}: {e}")
                skipped += 1
                continue
            if new_lines == list(recipe.get("recipeIngredient") or []):
                continue
            print(recipe.get("name"))
            for old, new in zip(recipe.get("recipeIngredient") or [], new_lines):
                if old != new:
                    print(f"   - {old}")
                    print(f"   + {new}")
            changed += 1
            if args.apply:
                recipe["recipeIngredient"] = new_lines
                recipe["dateModified"] = now
                recipe["modifiedBy"] = args.by
                recipes.upsert_recipe(recipe_id, json.dumps(recipe))
    finally:
        con.close()

    if args.apply:
        print(f"\nSaved {changed} recipes; skipped {skipped}.")
    else:
        print(f"\nDry run: {changed} recipes would change; {skipped} skipped. Nothing was saved "
              "(add --apply --by EMAIL to save).")
    if skipped:
        sys.exit(1)


if __name__ == "__main__":
    main()
