"""
Standard spelling for ingredient lines, applied when a recipe is saved.

- Unicode fractions become plain ones: "1½ cups" -> "1 1/2 cups".
- "to taste salt" becomes "salt, to taste".
- Units right after an amount get one spelling: tsp, Tbsp, cup/cups, oz,
  lb, pkg/pkgs, with no trailing period. A capital T means tablespoon and a
  small t means teaspoon, as in family recipe cards.

Only units that follow an amount change, so words like "T-bone" or "C&H"
are left alone. Headings are not changed.

for_parser() goes the other way for the one house unit the ingredient
parser doesn't know: it reads "pkg" as part of the food's name, so scaling
and nutrition hand it "package" instead.
"""
import re

from helpers import recipe_lines

FRACTIONS = {
    "¼": "1/4", "½": "1/2", "¾": "3/4",
    "⅓": "1/3", "⅔": "2/3",
    "⅕": "1/5", "⅖": "2/5", "⅗": "3/5", "⅘": "4/5",
    "⅙": "1/6", "⅚": "5/6",
    "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8",
}

# Lowercase spelling -> standard unit. "c" is handled on its own (a cup),
# and so are "T" and "t" (by their case).
UNITS = {
    "tablespoon": "Tbsp", "tablespoons": "Tbsp", "tbsp": "Tbsp",
    "tbsps": "Tbsp", "tbs": "Tbsp", "tbl": "Tbsp", "tbls": "Tbsp",
    "teaspoon": "tsp", "teaspoons": "tsp", "tsp": "tsp", "tsps": "tsp",
    "cup": "cup", "cups": "cups",
    "ounce": "oz", "ounces": "oz", "oz": "oz", "ozs": "oz",
    "pound": "lb", "pounds": "lb", "lb": "lb", "lbs": "lb",
    "package": "pkg", "pkg": "pkg", "packages": "pkgs", "pkgs": "pkgs",
}

# One number: 2, 1.5, 1/2 or 1 1/2.
NUMBER = r"\d+(?:\.\d+|/\d+|\s+\d+/\d+)?"
# An amount: one number, or a range such as 2-3 or 2 to 3.
AMOUNT = rf"{NUMBER}(?:\s*(?:-|to)\s*{NUMBER})?"
UNIT_WORDS = "|".join(sorted(list(UNITS) + ["c", "t"], key=len, reverse=True))
# A unit ends at a space, comma, semicolon, closing bracket or the end of the
# line; so "1 T-bone" is not a tablespoon.
UNIT = rf"(?P<unit>{UNIT_WORDS})\.?(?=[\s,;)]|$)"

# "2 Tbsp" and "8oz"
AFTER_AMOUNT = re.compile(rf"(?<![\d./])(?P<amount>{AMOUNT})\s*{UNIT}", re.IGNORECASE)
# "1 (8 oz) package"
AFTER_SIZE = re.compile(rf"(?<![\d./])(?P<amount>{AMOUNT})(?P<size>\s*\([^)]*\))\s*{UNIT}",
                        re.IGNORECASE)


def standardize_all(lines):
    """Saved ingredient lines, each standardized; headings left as they are."""
    result = []
    for line in lines:
        if recipe_lines.is_heading(line):
            result.append(line)
        else:
            result.append(standardize(line))
    return result


def standardize(line):
    """The line with standard fractions, "to taste" order and units."""
    line = plain_fractions(line)
    line = to_taste_last(line)
    line = AFTER_AMOUNT.sub(lambda m: m.group("amount") + " " + unit_for(m), line)
    line = AFTER_SIZE.sub(lambda m: m.group("amount") + m.group("size") + " " + unit_for(m), line)
    return line


def plain_fractions(line):
    for symbol, plain in FRACTIONS.items():
        # A whole number right before it gets a space: 1½ -> 1 1/2
        line = re.sub(rf"(\d)\s*{symbol}", rf"\1 {plain}", line)
        line = line.replace(symbol, plain)
    return line


def to_taste_last(line):
    match = re.match(r"to taste\b[\s:,-]*(.+)", line, re.IGNORECASE)
    if match is None:
        return line
    return match.group(1) + ", to taste"


def unit_for(match):
    """The standard spelling of the unit in an AFTER_AMOUNT/AFTER_SIZE match."""
    unit = match.group("unit")
    if unit == "T":
        return "Tbsp"
    if unit == "t":
        return "tsp"
    if unit == "C":
        return "C"           # could be Celsius: leave it
    # A bare "c" and packages take their plural from the amount
    # ("2 package" -> "2 pkgs"); cup and cups stay as typed.
    if unit.lower() == "c":
        single = "cup"
    elif UNITS[unit.lower()] in ("pkg", "pkgs"):
        single = "pkg"
    else:
        return UNITS[unit.lower()]
    if more_than_one(match.group("amount")):
        return single + "s"
    return single


def more_than_one(amount):
    """True if the amount (or the top of a range) is more than 1."""
    numbers = re.findall(NUMBER, amount)
    last = numbers[-1]
    total = 0.0
    for part in last.split():
        if "/" in part:
            top, bottom = part.split("/")
            total += int(top) / int(bottom)
        else:
            total += float(part)
    return total > 1


# "pkg" and "pkgs" as whole words, with or without a period
PKG = re.compile(r"\b(?P<word>pkgs?)\b\.?", re.IGNORECASE)


def for_parser(line):
    """The line as the ingredient parser reads it best: standardized first,
    since recipes saved before standardizing may still say "6 Tbls" or
    "2 T", which the parser takes as part of the food's name; then
    "1 pkg bacon" -> "1 package bacon" (the parser doesn't know "pkg")."""
    line = standardize(line)
    return PKG.sub(lambda match: "packages" if match.group("word").lower() == "pkgs" else "package", line)
