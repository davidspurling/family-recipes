"""
How many a recipe serves: the editor's Servings box, stored in the recipe
as schema.org recipeYield ("8", "1.5", or "" when not given).

Used by the recipe editor (checking what was typed) and the nutrition page
(the number to divide by).
"""
MAX = 1000
PROBLEM = "Servings must be a number more than 0, like 8 or 1.5 - or leave it empty"


def from_form(text):
    """(stored text, problem) for what was typed: ("8", None), ("", None)
    for an empty box, or (None, PROBLEM) for anything else."""
    text = str(text or "").strip()
    if not text:
        return "", None
    try:
        number = float(text)
    except ValueError:
        return None, PROBLEM
    if not 0 < number <= MAX:
        return None, PROBLEM
    return as_text(number), None


def as_text(number):
    """8.0 -> "8", 1.5 -> "1.5"."""
    if number == int(number):
        return str(int(number))
    return f"{number:g}"


def number(recipe_yield):
    """The stored servings as a number, or None when there isn't a plain one
    (empty, or an imported recipe's "2 loaves")."""
    stored, problem = from_form(recipe_yield)
    if problem or not stored:
        return None
    return float(stored)
