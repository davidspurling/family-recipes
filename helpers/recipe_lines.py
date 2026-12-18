"""
Section headings in a recipe's ingredient and direction lists.

A heading ("Frosting", "For the sauce") is stored as an ordinary line
written ***Frosting***. People don't type the stars: the recipe editor has a
heading button, and saving writes the stars. A line is a heading only if it
STARTS with *** - so a step that mentions "(*** see tip below)" is not one.

Used by the recipe page, the recipe editor, the recipe card and the cookbook,
so they all agree on what is a heading.
"""
import re

MARK = "***"


def is_heading(line):
    return str(line or "").lstrip().startswith(MARK)


def heading_text(line):
    """The heading's words, without the stars (however many were typed)."""
    return str(line or "").strip().strip("*").strip()


def make_heading(text):
    return f"{MARK}{heading_text(text)}{MARK}"


def items(lines):
    """A recipe's list as [{"heading": bool, "text": str}], blank lines left out."""
    if isinstance(lines, str):
        lines = [lines]
    result = []
    for line in lines or []:
        text = re.sub(r"\s+", " ", str(line or "")).strip()
        if not text:
            continue
        if is_heading(text):
            words = heading_text(text)
            if words:                        # a line of just stars isn't a heading
                result.append({"heading": True, "text": words})
        else:
            result.append({"heading": False, "text": text})
    return result


def from_form(lines, heading_flags):
    """The lines as saved from the editor. heading_flags runs alongside lines
    ("1" = the heading button is on). Headings are written the one standard
    way; lines that were typed with stars stay headings. Spaces are trimmed
    from the ends and runs of spaces become one. Blank lines (an added line
    left empty) are left out."""
    flags = list(heading_flags or [])
    saved = []
    for i, line in enumerate(lines or []):
        line = re.sub(r"\s+", " ", str(line or "")).strip()
        if not line:
            continue
        flagged = i < len(flags) and flags[i] == "1"
        if (flagged or is_heading(line)) and heading_text(line):
            saved.append(make_heading(line))
        else:
            saved.append(line)
    return saved
