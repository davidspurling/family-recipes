#!/usr/bin/env python3
"""
Find the nutrition estimate's gaps across every recipe: lines it can't
count, and lines it counts as a food that looks wrong. Runs on a PC
against a downloaded copy of the database (scripts/get_live_db.py), so the
site's own fixes (Change, Set weight, Add from label) are included.

   python scripts/check_nutrition_gaps.py --usda <fdc.sqlite>

To try an unreleased recipe-nutrition, put its source first on the path:
set PYTHONPATH to its src folder before running.

Writes, in the output folder (default local_data, never in git):

   nutrition_gaps.md     the report: coverage, lines not counted grouped
                         by ingredient name, doubtful matches
   nutrition_gaps.json   this run's numbers, so the next run can say what
                         changed (the previous one is kept as
                         nutrition_gaps_previous.json)

Read only: it never changes the database.
"""
import argparse
import collections
import datetime
import json
import os
import re
import shutil
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)   # the site folder
import config  # noqa: E402
from helpers import nutrition  # noqa: E402
from scripts.check_ingredient_lines import fixes_connection  # noqa: E402

REPORT = "nutrition_gaps.md"
SNAPSHOT = "nutrition_gaps.json"
PREVIOUS = "nutrition_gaps_previous.json"

# Words that say nothing about which food it is, left out when comparing an
# ingredient name with the USDA food's description
PLAIN_WORDS = {
    "and", "or", "of", "the", "with", "for", "fresh", "raw", "dry", "dried", "chopped", "sliced",
    "diced", "minced", "large", "small", "medium", "cup", "cups", "can", "canned", "whole", "ground",
    "frozen", "cooked", "nfs", "regular", "prepared", "plain",
}
# Words this short are skipped too ("a", "in")
MIN_WORD = 3
# Two words match when they start the same ("tomato", "tomatoes")
SAME_START = 4


def words(text):
    """The words of a name or description that say which food it is."""
    found = re.findall(r"[a-z]+", str(text or "").lower())
    return {word for word in found if len(word) >= MIN_WORD and word not in PLAIN_WORDS}


def looks_wrong(name, food):
    """True when the ingredient name and the USDA food share no word, like
    "cornflakes" counted as "Nuts, coconut meat, raw"."""
    name_words = words(name)
    food_words = words(food)
    if not name_words or not food_words:
        return False
    for a in name_words:
        for b in food_words:
            if a[:SAME_START] == b[:SAME_START]:
                return False
    return True


def scan(con):
    """Every food recipe's lines, sorted into what the report needs."""
    fixes_con = fixes_connection(con)
    result = {"recipes": 0, "measured": 0, "counted": 0, "no_amount": 0,
              "not_counted": [], "doubtful": []}
    for recipe_id, recipe_json in con.execute("SELECT recipe_id, recipe_json FROM recipe_tbl"):
        recipe = json.loads(recipe_json)
        if not nutrition.for_recipe(recipe):
            continue
        result["recipes"] += 1
        estimate = nutrition.estimate(recipe, fixes_con)
        result["no_amount"] += len(estimate["not_measured"])
        for line in estimate["lines"]:
            if not line["measured"]:
                continue
            result["measured"] += 1
            row = {"recipe": recipe.get("name"), "line": line["text"], "name": line["name"],
                   "food": line["food"], "reason": line["reason"], "grams": line["grams"], "kcal": line["kcal"]}
            if not line["counted"]:
                result["not_counted"].append(row)
                continue
            result["counted"] += 1
            if not line["label"] and looks_wrong(line["name"], line["food"]):
                result["doubtful"].append(row)
    return result


def by_name(rows):
    """[(ingredient name, [rows])], the names in the most recipes first."""
    groups = collections.defaultdict(list)
    for row in rows:
        groups[row["name"] or row["line"]].append(row)
    return sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))


def percent(part, whole):
    if not whole:
        return 0.0
    return 100.0 * part / whole


def changes(result, previous):
    """Lines that changed since the previous run, as report lines."""
    if previous is None:
        return ["No earlier run to compare with."]
    before = {(row["recipe"], row["line"]) for row in previous["not_counted"]}
    now = {(row["recipe"], row["line"]) for row in result["not_counted"]}
    out = [f"Before ({previous['date']}): {previous['counted']:,} of {previous['measured']:,} counted "
           f"({percent(previous['counted'], previous['measured']):.1f}%).",
           f"Newly counted: {len(before - now)}. Newly not counted: {len(now - before)}."]
    for recipe, line in sorted(now - before):
        out.append(f"- now not counted: **{recipe}**: `{line}`")
    return out


def table_cell(text):
    return str(text if text is not None else "").replace("|", "/")


def write_report(path, result, previous):
    measured = result["measured"]
    out = ["# Nutrition gaps", "",
           f"{result['date']}: {result['recipes']} food recipes. "
           f"{result['counted']:,} of {measured:,} measured lines counted "
           f"({percent(result['counted'], measured):.1f}%); {result['no_amount']} lines have no amount "
           "or aren't food.", "", "## Since the last run", ""]
    out += changes(result, previous)
    out += ["", f"## Not counted ({len(result['not_counted'])} lines)", "",
            "Grouped by ingredient name, the most recipes first.", "",
            "| Ingredient | Lines | Matched to | Reason | Example |", "|---|---|---|---|---|"]
    for name, rows in by_name(result["not_counted"]):
        first = rows[0]
        out.append(f"| {table_cell(name)} | {len(rows)} | {table_cell(first['food'])} | {table_cell(first['reason'])} "
                   f"| {table_cell(first['recipe'])}: `{table_cell(first['line'])}` |")
    out += ["", f"## Doubtful matches ({len(result['doubtful'])} lines)", "",
            "Counted, but the ingredient name and the USDA food share no word. Many are fine",
            "(\"cool whip\" is a dessert topping); check the rest.", "",
            "| Ingredient | Lines | Counted as | Example |", "|---|---|---|---|"]
    for name, rows in by_name(result["doubtful"]):
        first = rows[0]
        out.append(f"| {table_cell(name)} | {len(rows)} | {table_cell(first['food'])} "
                   f"| {table_cell(first['recipe'])}: `{table_cell(first['line'])}` |")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def main():
    parser = argparse.ArgumentParser(description="Find nutrition gaps in every recipe (read only).")
    parser.add_argument("--db", default=os.path.join(ROOT, "local_data", "recipe.db"), help="the database copy")
    parser.add_argument("--out", default=os.path.join(ROOT, "local_data"), help="folder for the report")
    parser.add_argument("--usda", help="the USDA food file (default: RECIPE_NUTRITION_DB)")
    args = parser.parse_args()

    if not os.path.isfile(args.db):
        sys.exit(f"No database at {args.db}")
    if args.usda:
        config.NUTRITION_DB = os.path.abspath(args.usda)
    if not nutrition.available():
        sys.exit("No nutrition estimate: recipe-nutrition, its parser or the USDA file is missing "
                 "(give --usda, or set RECIPE_NUTRITION_DB).")

    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        result = scan(con)
    finally:
        con.close()
    result["date"] = str(datetime.date.today())

    snapshot = os.path.join(args.out, SNAPSHOT)
    previous = None
    if os.path.exists(snapshot):
        with open(snapshot, encoding="utf-8") as f:
            previous = json.load(f)
        shutil.copyfile(snapshot, os.path.join(args.out, PREVIOUS))
    report = os.path.join(args.out, REPORT)
    write_report(report, result, previous)
    with open(snapshot, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, ensure_ascii=False)

    print(f"{result['counted']:,} of {result['measured']:,} measured lines counted "
          f"({percent(result['counted'], result['measured']):.1f}%): "
          f"{len(result['not_counted'])} not counted, {len(result['doubtful'])} doubtful.")
    print(f"Report: {report}")


if __name__ == "__main__":
    main()
