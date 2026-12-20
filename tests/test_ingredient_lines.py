"""
Ingredient lines get one standard spelling when a recipe is saved:
plain fractions, "salt, to taste", and tsp/Tbsp/cup/oz/lb/pkg after amounts.
"""
import pytest

from helpers import ingredient_lines
from conftest import ALICE, CAKE, get_recipe, login_as


@pytest.mark.parametrize("typed, saved", [
    # Unicode fractions
    ("½ cup sugar", "1/2 cup sugar"),
    ("1½ cups flour", "1 1/2 cups flour"),
    ("1 ¾ cups milk", "1 3/4 cups milk"),
    ("⅓ cup oil", "1/3 cup oil"),
    # "to taste" goes last
    ("to taste salt (and pepper)", "salt (and pepper), to taste"),
    ("To taste: pepper", "pepper, to taste"),
    ("salt, to taste", "salt, to taste"),
    # tablespoons
    ("2 TBSP butter", "2 Tbsp butter"),
    ("2 tablespoons butter", "2 Tbsp butter"),
    ("1 Tablespoon oil", "1 Tbsp oil"),
    ("2 Tbsp. butter", "2 Tbsp butter"),
    ("2 Tbls butter", "2 Tbsp butter"),
    # teaspoons
    ("1 teaspoon salt", "1 tsp salt"),
    ("2 teaspoons salt", "2 tsp salt"),
    ("1/2 tsp. salt", "1/2 tsp salt"),
    ("1 Tsp vanilla", "1 tsp vanilla"),
    # capital T is a tablespoon, small t a teaspoon
    ("1 T butter", "1 Tbsp butter"),
    ("1 T. butter", "1 Tbsp butter"),
    ("1 t salt", "1 tsp salt"),
    ("1/2 t. salt", "1/2 tsp salt"),
    ("2T sugar", "2 Tbsp sugar"),
    # cups
    ("1 Cup sugar", "1 cup sugar"),
    ("2 Cups sugar", "2 cups sugar"),
    ("2 c. sugar", "2 cups sugar"),
    ("1 c sugar", "1 cup sugar"),
    ("1/2 c sugar", "1/2 cup sugar"),
    ("1 1/2 c milk", "1 1/2 cups milk"),
    ("2-3 c broth", "2-3 cups broth"),
    # ounces, pounds, packages
    ("8 ounces cream cheese", "8 oz cream cheese"),
    ("8 oz. cream cheese", "8 oz cream cheese"),
    ("8oz cream cheese", "8 oz cream cheese"),
    ("2 lbs ground beef", "2 lb ground beef"),
    ("1 pound bacon", "1 lb bacon"),
    ("1.5 lb. chicken", "1.5 lb chicken"),
    ("1 package yeast", "1 pkg yeast"),
    ("2 packages yeast", "2 pkgs yeast"),
    ("2 package Oreo cookies", "2 pkgs Oreo cookies"),       # plural from the amount
    ("1 pkgs yeast", "1 pkg yeast"),
    ("2 cup sugar", "2 cup sugar"),                          # cup keeps what was typed
    ("1 (8 oz.) package cream cheese", "1 (8 oz) pkg cream cheese"),
    ("1-10 oz pkg marshmallows", "1-10 oz pkg marshmallows"),
    ("2 to 3 Tablespoons honey", "2 to 3 Tbsp honey"),
    ("1 Tbsp plus 1 teaspoon sugar", "1 Tbsp plus 1 tsp sugar"),
    ("1 cup sugar, 2 tablespoons reserved", "1 cup sugar, 2 Tbsp reserved"),
])
def test_standardize(typed, saved):
    assert ingredient_lines.standardize(typed) == saved


@pytest.mark.parametrize("line", [
    "1 T-bone steak",              # not a tablespoon
    "2 cups C&H sugar",
    "1 can tomatoes",
    "Tablespoon of butter for the pan",    # no amount before it
    "pkg of yeast",
    "180 C oven",                  # a capital C could be Celsius
    "2 large eggs",
    "a handful of chips",
    "3 cloves garlic",
    "2 tomatoes",
])
def test_left_alone(line):
    assert ingredient_lines.standardize(line) == line


def test_headings_are_not_changed():
    lines = ["***2 Tbsp. Topping***", "2 TBSP butter"]
    assert ingredient_lines.standardize_all(lines) == ["***2 Tbsp. Topping***", "2 Tbsp butter"]


def test_saving_a_recipe_standardizes_ingredients_only(client, db):
    login_as(client, ALICE)
    client.post("/save_recipe", data={
        "uuid": CAKE, "category": "Desserts", "recipe_name": "Chocolate Cake",
        "ingred[]": ["1½ c. flour", "to taste salt", "Topping"],
        "ingred_heading[]": ["0", "0", "1"],
        "directions[]": ["Add 2 TBSP butter."], "directions_heading[]": ["0"]})
    saved = get_recipe(db, CAKE)
    assert saved["recipeIngredient"] == ["1 1/2 cups flour", "salt, to taste", "***Topping***"]
    assert saved["recipeInstruction"] == ["Add 2 TBSP butter."]


@pytest.mark.parametrize("line, parser_line", [
    ("1 pkg bacon", "1 package bacon"),
    ("2 pkgs. crescent rolls", "2 packages crescent rolls"),
    ("1 (8 oz) Pkg cream cheese", "1 (8 oz) package cream cheese"),
    ("1 pkg/tray melting chocolate", "1 package/tray melting chocolate"),
    ("2 cups flour", "2 cups flour"),
    ("1 cup pkgd coconut", "1 cup pkgd coconut"),        # only the whole word
])
def test_for_parser_spells_out_pkg(line, parser_line):
    assert ingredient_lines.for_parser(line) == parser_line


@pytest.mark.parametrize("line, parser_line", [
    ("6 Tbls lemon juice", "6 Tbsp lemon juice"),
    ("6 Tbls. fresh lemon juice", "6 Tbsp fresh lemon juice"),
    ("2 T butter", "2 Tbsp butter"),
    ("1½ c sugar", "1 1/2 cups sugar"),
    ("2 package yeast", "2 packages yeast"),
])
def test_for_parser_standardizes_old_lines(line, parser_line):
    # Recipes saved before standardizing still have these spellings
    assert ingredient_lines.for_parser(line) == parser_line
