"""
The site's one set of colors (static/css/colors.css): the web pages, the
printed recipe page, the recipe cards and the cookbook PDF all use only
those colors, by name, and the text colors keep enough contrast.
"""
import glob
import json
import os
import re

import pytest

import config
from conftest import PROJECT_ROOT
from helpers import cookbook

COLORS_CSS = os.path.join(PROJECT_ROOT, "static", "css", "colors.css")

# Everything that sets colors, apart from colors.css itself
STYLED_FILES = sorted(
    glob.glob(os.path.join(PROJECT_ROOT, "templates", "*.html"))
    + glob.glob(os.path.join(PROJECT_ROOT, "static", "css", "*.css"))
    + glob.glob(os.path.join(PROJECT_ROOT, "static", "js", "*.js"))
    + glob.glob(os.path.join(PROJECT_ROOT, "cookbook_layout", "*.css"))
    + glob.glob(os.path.join(PROJECT_ROOT, "cookbook_layout", "*.html")))
STYLED_FILES = [path for path in STYLED_FILES if os.path.basename(path) != "colors.css"]

WHITE = {"#fff", "#ffffff"}
SHADOW = re.compile(r"rgba\(0, 0, 0, [.0-9]+\)")     # black shadows are fine


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def palette():
    """colors.css as {name: value}"""
    return dict(re.findall(r"--([a-z-]+):\s*([^;]+);", read(COLORS_CSS)))


def hex_palette():
    return {name: value for name, value in palette().items() if value.startswith("#")}


def short(path):
    return os.path.relpath(path, PROJECT_ROOT)


# ------------------------------------------------------------ one set of colors
@pytest.mark.parametrize("path", STYLED_FILES, ids=short)
def test_only_named_colors(path):
    text = read(path)
    text = re.sub(r'<meta name="theme-color" content="#[0-9a-f]+">', "", text)   # checked below
    text = SHADOW.sub("", text)
    stray = [c for c in re.findall(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", text) if c.lower() not in WHITE]
    stray += re.findall(r"rgba?\([^)]*\)", text)
    assert stray == [], f"{short(path)}: use a named color from colors.css instead of {stray}"


@pytest.mark.parametrize("path", STYLED_FILES, ids=short)
def test_every_named_color_exists(path):
    text = read(path)
    defined = set(palette()) | set(re.findall(r"--([a-z-]+):", text))   # plus the file's own...
    defined |= set(re.findall(r"""setProperty\(["']--([a-z-]+)""", text))   # ...and its script's (card size)
    used = set(re.findall(r"var\(--([a-z-]+)", text))
    assert used - defined == set(), f"{short(path)} names colors colors.css doesn't have"


def test_colors_in_embedded_pictures_are_from_the_set():
    # an SVG inside the cookbook CSS can't name a color, so it writes one (%23 is #)
    colors = set(hex_palette().values())
    for c in re.findall(r"%23([0-9a-fA-F]{6})", read(os.path.join(PROJECT_ROOT, "cookbook_layout", "cookbook.css"))):
        assert "#" + c.lower() in colors


def test_phone_title_bar_is_the_menu_bar_color(client):
    espresso = palette()["espresso"]
    assert f'<meta name="theme-color" content="{espresso}">' in client.get("/login").data.decode()
    assert json.loads(client.get("/site.webmanifest").data)["theme_color"] == espresso


def test_every_page_loads_the_colors(client):
    from conftest import ALICE, CAKE, login_as
    assert "/static/css/colors.css" in client.get("/login").data.decode()
    login_as(client, ALICE)
    assert "/static/css/colors.css" in client.get(f"/recipe_card?recipe_id={CAKE}").data.decode()


def test_cookbook_loads_the_colors(db_path):
    html = cookbook.render_html(cookbook.load_sections(db_path), cookbook.title_page(db_path))
    css_links = re.findall(r'<link rel="stylesheet" href="([^"]+)">', html)
    assert css_links[0].endswith("/static/css/colors.css") and css_links[0].startswith("file:")
    assert os.path.isfile(cookbook.COLORS_CSS)


def test_tag_color_choices_all_have_a_color():
    css = read(os.path.join(PROJECT_ROOT, "static", "css", "mystyles.css"))
    for badge_class in config.TAG_COLOR_CHOICES:
        assert f".{badge_class} " in css or f".{badge_class}{{" in css, badge_class


# ------------------------------------------------------------ contrast (WCAG AA)
def luminance(color):
    def channel(c):
        c /= 255
        if c <= 0.03928:
            return c / 12.92
        return ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a, b):
    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


# (text color, background, what it is, needed): text 4.5:1, box and button edges 3:1
PAIRS = [
    ("teal", "white", "links", 4.5),
    ("teal", "parchment-light", "step numbers in the editor", 4.5),
    ("teal-dark", "white", "links when pointed at", 4.5),
    ("text", "marigold", "the Screen-on button", 4.5),
    ("terracotta", "white", "terracotta text (recipe card titles)", 4.5),
    ("white", "terracotta", "Save and other main buttons", 4.5),
    ("white", "terracotta-dark", "main buttons when pointed at", 4.5),
    ("brown", "white", "headings", 4.5),
    ("brown", "parchment", "heading on the welcome box", 4.5),
    ("brown", "parchment-light", "card headers, step numbers, info messages", 4.5),
    ("light-brown", "white", "small headings in print and the cookbook", 4.5),
    ("gray-text", "white", "bylines, dates, hints", 4.5),
    ("gray-text", "parchment-light", "story text on the recipe page", 4.5),
    ("text", "white", "body text in print", 4.5),
    ("white", "espresso", "site name on the menu bar", 4.5),
    ("white", "sage", "add buttons, green tags", 4.5),
    ("white", "brick", "Delete when pointed at, red tags", 4.5),
    ("brick", "white", "Delete and error text", 4.5),
    ("brick", "brick-pale", "removed text in a recipe's history", 4.5),
    ("espresso", "sage-pale", "success messages", 4.5),
    ("espresso", "gold-pale", "warnings", 4.5),
    ("espresso", "brick-pale", "error messages", 4.5),
    ("text", "gold", "yellow tags", 4.5),
    ("white", "gray-text", "gray tags", 4.5),
    ("white", "tag-blue", "blue tags", 4.5),
    ("white", "tag-teal", "teal tags", 4.5),
    ("white", "tag-purple", "purple tags", 4.5),
    ("box-edge", "white", "edges of input boxes and buttons", 3),
    ("terracotta", "white", "edge of the box being typed in", 3),
]


@pytest.mark.parametrize("text, background, what, needed", PAIRS, ids=[p[2] for p in PAIRS])
def test_contrast(text, background, what, needed):
    colors = dict(hex_palette(), white="#ffffff")
    assert contrast(colors[text], colors[background]) >= needed, what
