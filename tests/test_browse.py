"""
Browsing: home page lists, category and tag lists, search.
"""
import re

import pytest

from conftest import BREAD, CAKE, SOUP


def recipe_ids(html):
    """Recipe ids linked from a page, in the order they appear."""
    return re.findall(r"view_recipe\?recipe_id=([\w-]+)", html)


def home_sections(client):
    page = client.get("/").data.decode()
    recent, rest = page.split("Most Visited", 1)
    return recipe_ids(recent), recipe_ids(rest)


def test_recently_added_newest_first(client):
    recent, _ = home_sections(client)
    assert recent == [SOUP, BREAD, CAKE]   # created Mar, Feb, Jan


def test_most_visited_most_views_first(client):
    _, visited = home_sections(client)
    assert visited == [SOUP, BREAD, CAKE]  # 10, 7, 3 views


def test_most_visited_follows_new_views(client):
    for _ in range(8):
        client.post("/count_view", data={"recipe_id": CAKE})   # cake now 11 views
    _, visited = home_sections(client)
    assert visited[0] == CAKE


def test_home_page_shows_author_names_and_tags(client):
    page = client.get("/").data.decode()
    assert "Alice" in page and "Bob" in page
    for tag in ["quick", "holiday", "italian"]:
        assert f"tag_name={tag}" in page


def test_list_by_category(client):
    html = client.get("/list_recipes?category=Desserts").data.decode()
    assert recipe_ids(html) == [CAKE]


def test_list_by_empty_category(client):
    html = client.get("/list_recipes?category=Beverages").data.decode()
    assert recipe_ids(html) == []


def test_list_by_tag(client):
    assert recipe_ids(client.get("/list_recipes?tag_name=quick").data.decode()) == [SOUP]
    assert recipe_ids(client.get("/list_recipes?tag_name=holiday").data.decode()) == []


def test_list_with_no_filter_shows_nothing_but_works(client):
    assert client.get("/list_recipes").status_code == 200


@pytest.mark.parametrize("term, expected", [
    ("cake", [CAKE]),            # name
    ("CHICKEN", [SOUP]),         # name, any case
    ("cocoa", [CAKE]),           # ingredient
    ("simmer", [SOUP]),          # instructions
    ("garlic", [BREAD]),         # name and ingredient - listed once
    ("pineapple", []),           # nothing
])
def test_search(client, term, expected):
    html = client.post("/list_recipes", data={"search": term}).data.decode()
    assert recipe_ids(html) == expected


def test_search_results_sorted_by_category_then_name(client):
    # "a" matches all three; order is Breads And Rolls, Desserts, Soups
    html = client.post("/list_recipes", data={"search": "a"}).data.decode()
    assert recipe_ids(html) == [BREAD, CAKE, SOUP]


def test_robots_txt_keeps_crawlers_out(client):
    response = client.get("/robots.txt")
    assert response.status_code == 200
    assert response.mimetype == "text/plain"
    lines = [line.strip() for line in response.data.decode().splitlines()]
    assert "User-agent: *" in lines
    assert "Disallow: /" in lines


def test_search_treats_special_characters_as_text(client):
    for term in ["'", '"', "%", "_", "; DROP TABLE recipe_tbl;--"]:
        assert client.post("/list_recipes", data={"search": term}).status_code == 200
    assert recipe_ids(client.get("/list_recipes?category=Desserts").data.decode()) == [CAKE]


def test_home_is_highlighted_only_on_the_home_page(client):
    home = client.get("/").data.decode()
    assert '<li class="nav-item active">' in home and 'aria-current="page">Home</a>' in home
    recipe = client.get(f"/view_recipe?recipe_id={CAKE}").data.decode()
    assert 'aria-current="page">Home' not in recipe and "(current)" not in recipe
    assert 'class="navbar-brand" href="/">' in recipe and 'tabindex="-1">' not in recipe.split("</nav>")[0]
