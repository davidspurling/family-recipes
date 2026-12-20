"""
Scaling a recipe's ingredients on the recipe page: 1/2x, 1 1/2x, 2x or 3x,
"Exact" (every amount times the factor) or "Smart" (salt, spices and chili
scaled a little less; recipe-scaler's SUGGESTED curves).

Uses the recipe-scaler package and its ingredient-parser-nlp adapter
(pip install recipe-scaler[nlp]). Both are optional, like WeasyPrint: without
them the site works, but the recipe page shows no scale buttons.

Only what's shown changes; the saved recipe never does.
"""
import importlib.util
import logging
from fractions import Fraction

from helpers import ingredient_lines, parser_lock

# The choices on the page: URL value -> (multiplier, button label)
FACTORS = {
    "0.5": (Fraction(1, 2), "½×"),
    "1": (Fraction(1), "1×"),
    "1.5": (Fraction(3, 2), "1½×"),
    "2": (Fraction(2), "2×"),
    "3": (Fraction(3), "3×"),
}

EXACT = "exact"
SMART = "smart"
MODES = (EXACT, SMART)
DEFAULT_MODE = EXACT

NOT_SCALED_NOTE = "Couldn't read this amount: not scaled."
DIRECTIONS_NOTE = "Amounts in the directions aren't changed."

# Icon for a note we have no icon for (e.g. one added to recipe-scaler later)
OTHER_ICON = ("fa-solid fa-circle-info", "teal")

log = logging.getLogger(__name__)


def note_icons():
    """Each note recipe-scaler gives, with its icon: (Font Awesome classes,
    color name from colors.css)."""
    from recipe_scaler import scale

    return {
        scale.CURVED_NOTE: ("fa-solid fa-scale-unbalanced", "teal"),
        scale.SEASONING_NOTE: ("fa-solid fa-mortar-pestle", "teal"),
        scale.LEAVENER_NOTE: ("fa-solid fa-triangle-exclamation", "terracotta"),
        scale.FIXED_NOTE: ("fa-solid fa-lock", "sage"),
        scale.EGG_NOTE: ("fa-solid fa-egg", "light-brown"),
        scale.TIME_NOTE: ("fa-regular fa-clock", "gray-text"),
        scale.PAN_NOTE: ("fa-solid fa-fire-burner", "gray-text"),
        NOT_SCALED_NOTE: ("fa-solid fa-circle-question", "brick"),
        DIRECTIONS_NOTE: ("fa-solid fa-list-ol", "gray-text"),
    }


def with_icons(notes, icons):
    """Note texts as [{"text", "icon", "color"}]."""
    result = []
    for text in notes:
        icon, color = icons.get(text, OTHER_ICON)
        result.append({"text": text, "icon": icon, "color": color})
    return result


def notes_box(items, recipe_wide):
    """Every note on the page, each once: the ingredients' notes in the
    order they first appear, then the notes for the whole recipe."""
    seen = []
    for item in items:
        for note in item["notes"]:
            if note not in seen:
                seen.append(note)
    for note in recipe_wide:
        if note not in seen:
            seen.append(note)
    return seen


def available():
    """True when recipe-scaler and its parser are installed."""
    for package in ("recipe_scaler", "ingredient_parser"):
        if importlib.util.find_spec(package) is None:
            return False
    return True


def factor_from(value):
    """The URL's scale value as a key of FACTORS; "1" for anything else
    (no value, or an old or hand-typed link)."""
    if value in FACTORS:
        return value
    return "1"


def mode_from(value, remembered=None):
    """The URL's mode, else the one remembered from last time, else the default."""
    if value in MODES:
        return value
    if remembered in MODES:
        return remembered
    return DEFAULT_MODE


def is_baked(directions):
    """A rough guess from the directions, for the "use a bigger pan" note."""
    for item in directions:
        words = item["text"].lower()
        if "oven" in words or "bake" in words:
            return True
    return False


def scale_items(items, factor_key, mode):
    """Scale ingredient items from recipe_lines.items().

    Returns the same list shape with each line's text replaced by the scaled
    text, plus "notes": advice for the cook, possibly none, each with its
    icon (see with_icons). Headings stay as they are.
    """
    # Imported here so pages that don't scale never load the parser's model
    from recipe_scaler import SUGGESTED, format_ingredient, scale_ingredient

    multiplier = FACTORS[factor_key][0]
    exponents = None
    if mode == SMART:
        exponents = SUGGESTED

    icons = note_icons()
    result = []
    for item in items:
        if item["heading"]:
            result.append({"heading": True, "text": item["text"], "notes": []})
            continue
        try:
            scaled = scale_ingredient(parse_line(item["text"]), multiplier, exponents=exponents)
            # Back in the site's spelling: "2 pkgs", "2 Tbsp"
            text = ingredient_lines.standardize(format_ingredient(scaled))
            notes = list(scaled.notes)
        except Exception:
            # One odd line mustn't break the page: show it as written, marked
            log.exception("Couldn't scale ingredient line %r", item["text"])
            text = item["text"]
            notes = [NOT_SCALED_NOTE]
        result.append({"heading": False, "text": text, "notes": with_icons(notes, icons)})
    return result


def parse_line(text):
    """The parser's reading of one ingredient line (one thread at a time:
    see parser_lock)."""
    from recipe_scaler.adapters.ingredient_parser_nlp import parse
    with parser_lock.LOCK:
        return parse(ingredient_lines.for_parser(text))


def ingredient_name(text):
    """Just the ingredient ("1 (15 oz) can black beans, drained" -> "black
    beans"), for a shopping list. The line as it is when the parser isn't
    installed, finds no name, or fails."""
    if not available():
        return text
    try:
        name = parse_line(text).name
    except Exception:
        log.warning("Couldn't read the ingredient name in %r", text, exc_info=True)
        return text
    if not name or not name.strip():
        return text
    return name.strip()


def recipe_notes(factor_key, baked):
    """Notes for the whole recipe at this scale (cooking time, pan size,
    directions unchanged), each with its icon."""
    from recipe_scaler import recipe_notes as scaler_notes

    notes = scaler_notes(FACTORS[factor_key][0], baked=baked) + [DIRECTIONS_NOTE]
    return with_icons(notes, note_icons())
