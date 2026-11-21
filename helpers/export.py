"""
"Download everything": every recipe in one ZIP file, so the family keeps
its recipes if the site ever goes away.

The ZIP holds:
  recipes.json   every recipe as schema.org Recipe data (the standard format
                 recipe apps and websites read), with its tags and comments
  <title>.pdf    the printable cookbook, when one has been built
  README.txt     what the files are

Like the recipe page, it shows people by name and never holds an email
address. User accounts and passwords are left out.
"""
import json
import os
import re
import zipfile
from datetime import datetime

from helpers.recipe_db import RecipeDB
from helpers.recipe_schema import recipe_schema
from helpers.user_db import name_to_show

README = """\
{site_name} - all recipes, downloaded {when}

recipes.json
    All {count} recipes, in schema.org Recipe format: the standard format
    recipe websites and apps use, so other recipe apps can import them.
    It's plain text - any text editor can open it. Each recipe has its
    tags (as "keywords") and its comments.
{cookbook_line}
User accounts and passwords are not included.
"""


def safe_file_name(name):
    """name with the characters Windows and Mac don't allow in file names
    taken out."""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", name).strip(" .")
    if not cleaned:
        return "recipes"
    return cleaned


def all_recipes(con, recipe_url, user_name):
    """Every recipe as schema.org data, sorted by name.
    recipe_url(recipe_id) gives a recipe's web address; user_name(email)
    gives a user's name ("" if they aren't a user)."""
    recipe_db = RecipeDB(con)
    tags = recipe_db.get_all_recipe_tags()
    recipes = []
    for recipe_id, recipe in recipe_db.get_all_recipes():
        author = recipe.get("author") or ""
        data = recipe_schema(recipe, recipe_url(recipe_id), name_to_show(author, user_name(author)))
        data["identifier"] = recipe_id
        if recipe.get("dateModified"):
            data["dateModified"] = str(recipe["dateModified"])[:10]
        if tags.get(recipe_id):
            data["keywords"] = ", ".join(tags[recipe_id])
        comments = []
        for c in recipe_db.get_comments(recipe_id):
            comment = {"@type": "Comment", "text": c["text"], "dateCreated": c["created_at"]}
            # get_comments falls back to the email address for a removed user
            name = name_to_show(c["name"], "")
            if name:
                comment["author"] = {"@type": "Person", "name": name}
            comments.append(comment)
        if comments:
            data["comment"] = comments
        recipes.append(data)
    recipes.sort(key=lambda r: r["name"].lower())
    return recipes


def write_zip(fileobj, recipes, site_name, cookbook_pdf=None, cookbook_title=""):
    """Write the ZIP to fileobj. cookbook_pdf: the cookbook's path, or None."""
    when = datetime.now().strftime("%Y-%m-%d %H:%M")
    cookbook_line = ""
    with zipfile.ZipFile(fileobj, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("recipes.json", json.dumps(recipes, indent=2, ensure_ascii=False))
        if cookbook_pdf:
            pdf_name = safe_file_name(cookbook_title or "Cookbook") + ".pdf"
            built = datetime.fromtimestamp(os.path.getmtime(cookbook_pdf)).strftime("%Y-%m-%d")
            z.write(cookbook_pdf, pdf_name)
            cookbook_line = (f"\n{pdf_name}\n    The printable cookbook, as last built ({built}). "
                             "Recipes added or changed since then are only in recipes.json.\n")
        z.writestr("README.txt", README.format(site_name=site_name, when=when, count=len(recipes),
                                               cookbook_line=cookbook_line))
