"""
"Download everything": every recipe in one ZIP file, so the family keeps
its recipes if the site ever goes away.

The ZIP holds:
  recipes.json   every recipe as schema.org Recipe data (the standard format
                 recipe apps and websites read), with its tags and comments
  <title>.pdf    the printable cookbook, when one has been built
  Original recipes/
                 the pictures of the original recipes, named after each recipe
  README.txt     what the files are

Like the recipe page, it shows people by name and never holds an email
address. User accounts and passwords are left out.
"""
import json
import logging
import os
import re
import zipfile
from datetime import datetime

from helpers import recipe_images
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
{cookbook_line}{pictures_line}
User accounts and passwords are not included.
"""

PICTURE_FOLDER = "Original recipes"

log = logging.getLogger(__name__)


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


def original_pictures(con, image_folder):
    """The pictures of the original recipes, for the ZIP: [(name in the ZIP,
    path of the file)]. Each is named after its recipe ("Chocolate Cake.jpg",
    "Chocolate Cake 2.jpg" for a second picture or a second recipe of that name)."""
    names = {recipe_id: recipe.get("name") or "" for recipe_id, recipe in RecipeDB(con).get_all_recipes()}
    used = set()
    pictures = []
    for recipe_id, file_name in recipe_images.all_images(con):
        path = os.path.join(image_folder, file_name)
        if not os.path.isfile(path):
            # one lost file shouldn't stop the family getting everything else
            log.warning(f"Recipe picture {path} is missing - left out of the download")
            continue
        base = safe_file_name(names.get(recipe_id, ""))
        zip_name = f"{PICTURE_FOLDER}/{base}.jpg"
        number = 2
        while zip_name.lower() in used:
            zip_name = f"{PICTURE_FOLDER}/{base} {number}.jpg"
            number += 1
        used.add(zip_name.lower())
        pictures.append((zip_name, path))
    return pictures


def write_zip(fileobj, recipes, site_name, cookbook_pdf=None, cookbook_title="", pictures=()):
    """Write the ZIP to fileobj. cookbook_pdf: the cookbook's path, or None.
    pictures: [(name in the ZIP, path)] from original_pictures."""
    when = datetime.now().strftime("%Y-%m-%d %H:%M")
    cookbook_line = ""
    pictures_line = ""
    with zipfile.ZipFile(fileobj, "w", zipfile.ZIP_DEFLATED) as z:
        # JPEGs are already compressed: stored as they are, which is faster
        for zip_name, path in pictures:
            z.write(path, zip_name, compress_type=zipfile.ZIP_STORED)
        if pictures:
            pictures_line = (f"\n{PICTURE_FOLDER}/\n    {len(pictures)} pictures of the original recipes "
                             "(the handwritten cards and cookbook pages), named after each recipe.\n")
        z.writestr("recipes.json", json.dumps(recipes, indent=2, ensure_ascii=False))
        if cookbook_pdf:
            pdf_name = safe_file_name(cookbook_title or "Cookbook") + ".pdf"
            built = datetime.fromtimestamp(os.path.getmtime(cookbook_pdf)).strftime("%Y-%m-%d")
            z.write(cookbook_pdf, pdf_name)
            cookbook_line = (f"\n{pdf_name}\n    The printable cookbook, as last built ({built}). "
                             "Recipes added or changed since then are only in recipes.json.\n")
        z.writestr("README.txt", README.format(site_name=site_name, when=when, count=len(recipes),
                                               cookbook_line=cookbook_line, pictures_line=pictures_line))
