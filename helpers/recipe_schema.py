"""
The recipe as schema.org Recipe data, for the recipe page.

Recipe websites put this in their pages so other sites and apps can import
them (our own importer reads it too). It's built only from what the page
already shows - never the stored recipe itself, which holds the author's
email address.
"""
from helpers import recipe_lines


def recipe_schema(recipe, url, author_name=""):
    data = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": recipe.get("name") or "",
        "url": url,
    }
    if recipe.get("recipeCategory"):
        data["recipeCategory"] = recipe["recipeCategory"]
    if recipe.get("story"):
        data["description"] = recipe["story"]
    if author_name:
        data["author"] = {"@type": "Person", "name": author_name}
    if recipe.get("dateCreated"):
        data["datePublished"] = str(recipe["dateCreated"])[:10]

    # Ingredient lists have no sections in schema.org: a heading becomes a
    # line like "Frosting:", which reads naturally in any app
    ingredients = []
    for item in recipe_lines.items(recipe.get("recipeIngredient")):
        if item["heading"]:
            ingredients.append(item["text"] + ":")
        else:
            ingredients.append(item["text"])
    data["recipeIngredient"] = ingredients

    # Directions: steps, with each heading starting a named section. Steps
    # before the first heading aren't in a section.
    instructions = []
    section = None
    for item in recipe_lines.items(recipe.get("recipeInstruction")):
        if item["heading"]:
            section = {"@type": "HowToSection", "name": item["text"], "itemListElement": []}
            instructions.append(section)
            continue
        step = {"@type": "HowToStep", "text": item["text"]}
        if section is None:
            instructions.append(step)
        else:
            section["itemListElement"].append(step)
    data["recipeInstructions"] = instructions
    return data
