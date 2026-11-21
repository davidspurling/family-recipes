"""
Makes a demo copy of the site, filled with made-up recipes, people, tags and
comments (scripts/demo_data.json) - for trying the site out and for
screenshots, with no real family data anywhere.

    python scripts/make_demo_site.py [folder]          (default: demo_data)

Then start the site on it:

    RECIPE_DATA_DIR=demo_data flask --app app run      (Windows: windows\\demo_server.bat)

and log in as rose@example.com (an admin) or sam@example.com, password
demo-recipes. The folder must not hold a site already: delete it to start over.
"""
import argparse
import json
import os
import sqlite3
import sys

# Run from anywhere: the site's own code builds the database
SITE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SITE)

from helpers import db_setup, site_settings, tags  # noqa: E402
from helpers.recipe_db import RecipeDB  # noqa: E402
from helpers.user_db import UserDB  # noqa: E402

DEMO_DATA = os.path.join(SITE, "scripts", "demo_data.json")
NEW_RECIPE = os.path.join(SITE, "database", "new_recipe.json")


def recipe_json(base, recipe, version):
    """The stored form of a recipe: the empty template, filled in.
    version: the fields of this version (ingredients, directions...)"""
    data = dict(base)
    data.update({
        "uuid": recipe["id"],
        "name": recipe["name"],
        "recipeCategory": recipe["category"],
        "author": recipe["author"],
        "dateCreated": recipe["created"],
        "recipeIngredient": version["ingredients"],
        "recipeInstruction": version["directions"],
    })
    if recipe.get("story"):
        data["story"] = recipe["story"]
    return json.dumps(data)


def add_recipe(con, base, recipe):
    recipe_db = RecipeDB(con)
    # Older versions first: each save of a newer one keeps the one before in
    # the recipe's history (a database trigger), as editing on the site does
    for earlier in recipe.get("earlier_versions", []):
        recipe_db.upsert_recipe(recipe["id"], recipe_json(base, recipe, earlier))
    current = json.loads(recipe_json(base, recipe, recipe))
    if recipe.get("modified"):
        current["dateModified"] = recipe["modified"]
        current["modifiedBy"] = recipe["author"]
    recipe_db.upsert_recipe(recipe["id"], json.dumps(current))

    recipe_db.update_recipe_tags(recipe["id"], recipe.get("tags", []))
    with con:
        con.execute("INSERT INTO recipe_views_tbl (recipe_id, recipe_views) VALUES (?, ?)",
                    (recipe["id"], recipe.get("views", 0)))
        for comment in recipe.get("comments", []):
            con.execute("INSERT INTO recipe_comments_tbl (recipe_id, user_email, comment, created_at) "
                        "VALUES (?, ?, ?, ?)", (recipe["id"], comment["by"], comment["text"], comment["at"]))


def make_demo_site(folder):
    db_path = os.path.join(folder, "recipe.db")
    if os.path.exists(db_path):
        sys.exit(f"{db_path} already exists - delete the folder to make a fresh demo")

    with open(DEMO_DATA, encoding="utf-8") as f:
        demo = json.load(f)
    with open(NEW_RECIPE, encoding="utf-8") as f:
        base = json.load(f)

    db_setup.init_db(db_path)             # exactly as a new install
    con = sqlite3.connect(db_path)
    try:
        site_settings.save(con, site_name=demo["site_name"], home_intro=demo["home_intro"])
        users = UserDB(con)
        for user in demo["users"]:
            users.create_user(user["email"], user["name"], user["role"], demo["password"])
        for name, color in demo["tags"].items():
            tags.add(con, name, color)
        for number, recipe in enumerate(demo["recipes"], start=1):
            add_recipe(con, base, dict(recipe, id=f"demo-{number:02d}"))
    finally:
        con.close()
    return demo


def main():
    parser = argparse.ArgumentParser(description="Make a demo copy of the site with made-up recipes.")
    parser.add_argument("folder", nargs="?", default=os.path.join(SITE, "demo_data"),
                        help="data folder to create (default: demo_data in the site folder)")
    args = parser.parse_args()
    demo = make_demo_site(args.folder)
    admin = next(user for user in demo["users"] if user["role"] == "admin")
    print(f"Made a demo site with {len(demo['recipes'])} recipes in {os.path.abspath(args.folder)}")
    print(f"Log in as {admin['email']} (admin) - password: {demo['password']}")


if __name__ == "__main__":
    main()
