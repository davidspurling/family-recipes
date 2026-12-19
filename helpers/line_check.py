"""
Ingredient lines the parser may misread, found when a recipe is saved (a
note for the person saving it) and by scripts/check_ingredient_lines.py
for the whole site.

problems(lines) returns [(line, problem), ...]. The checks:
- a bracket that isn't closed ("cut into 1" - the line was cut off)
- no ingredient name the parser can find
- a line that starts with a unit, with no amount ("teaspoon lemon zest":
  the parser quietly takes it as 1)
- a word in the ingredient's name that looks like a typo of a common
  recipe word ("paremesan", close to parmesan)

The last two need the ingredient parser (recipe-scaler[nlp]); without it
only brackets are checked. Typos: the parser comes with recipe words in
order of how often they appear (word stems: "chees" for cheese). A name
word whose stem isn't one of the most common ones, but is close to one,
is reported; a word close to none (a brand like Cholula) is not. The
close word isn't shown: it's a stem, often not a whole word ("pierc").
"""
import difflib
import gzip
import importlib.resources
import re

from helpers import ingredient_lines, recipe_lines, scaling

# How many of the parser's most common recipe words count as known
COMMON_WORDS = 3000
# How alike a word and a common word must be to call it a typo (0 to 1)
TYPO_CUTOFF = 0.8
# Ordinary words that turn up in ingredient names but aren't recipe words
PLAIN_WORDS = {
    "about", "also", "and", "any", "each", "four", "from", "have", "into", "just", "like", "minus", "more",
    "only", "other", "plus", "same", "some", "such", "than", "that", "then", "this", "thousand", "very",
    "with", "your",
}

_common_stems = None


def common_stems():
    """The parser's most common recipe word stems, in order (read once)."""
    global _common_stems
    if _common_stems is None:
        path = importlib.resources.files("ingredient_parser") / "en/data/ingredient_embeddings.35d.glove.txt.gz"
        stems = []
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                word = line.split(" ", 1)[0]
                if word.isalpha():
                    stems.append(word)
                if len(stems) >= COMMON_WORDS:
                    break
        _common_stems = stems
    return _common_stems


def looks_like_typo(word):
    """True if the word is close to a common recipe word but isn't one."""
    from ingredient_parser.en._utils import stem

    word = word.lower()
    if len(word) < 4 or word in PLAIN_WORDS:
        return False
    stems = common_stems()
    word_stem = stem(word)
    if word_stem in stems:
        return False
    close = difflib.get_close_matches(word_stem, stems, n=1, cutoff=TYPO_CUTOFF)
    return len(close) > 0


def problems(lines):
    """[(line, problem)] for ingredient lines (headings are skipped)."""
    found = []
    for line in lines:
        text = str(line).strip()
        if not text or recipe_lines.is_heading(text):
            continue
        problem = line_problem(text)
        if problem:
            found.append((text, problem))
    return found


def line_problem(text):
    """What's wrong with one ingredient line, or None."""
    if text.count("(") != text.count(")"):
        return "a bracket isn't closed - is the line cut off?"
    first = re.match(r"[A-Za-z]+", text)
    if first and first.group(0).lower() in ingredient_lines.UNITS:
        return f'no amount before "{first.group(0)}"'
    if not scaling.available():
        return None
    ingredient = scaling.parse_line(ingredient_lines.standardize(text))
    name = (ingredient.name or "").strip()
    if not name:
        return "no ingredient name found"
    typos = []
    for word in re.findall(r"[A-Za-z]+", name):
        if looks_like_typo(word):
            typos.append(f'"{word}"')
    if typos:
        return "check the spelling of " + ", ".join(typos)
    return None
