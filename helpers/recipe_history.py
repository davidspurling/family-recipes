"""
Recipe history: turn the saved versions of a recipe into a timeline and
work out what changed between two versions.

The database keeps an old copy of a recipe every time it is saved or
deleted (recipe_history_tbl). The versions of a recipe are those old
copies, oldest first, followed by the current recipe.
"""
import difflib
import json

# Bookkeeping fields - a save that changes only these isn't a real change
IGNORED_FIELDS = {"dateModified", "modifiedBy"}

# Fields shown in the comparison, in this order
TEXT_FIELDS = [("name", "Name"), ("recipeCategory", "Category"), ("author", "Author"),
               ("story", "Story")]
LIST_FIELDS = [("recipeIngredient", "Ingredients"), ("recipeInstruction", "Instructions")]


def content(recipe):
    """The parts of a recipe that matter when deciding if anything changed."""
    return {k: v for k, v in recipe.items() if k not in IGNORED_FIELDS}


def author_changed(old, new):
    """Old recipes stored the author's name ("Jane Smith"); they were later
    switched to email addresses. That switch isn't a real change."""
    old_author = old.get("author")
    new_author = new.get("author")
    if old_author == new_author:
        return False
    old_was_a_name = isinstance(old_author, str) and old_author != "" and "@" not in old_author
    new_is_an_email = isinstance(new_author, str) and "@" in new_author
    if old_was_a_name and new_is_an_email:
        return False
    return True


def _content_without_author(recipe):
    fields = content(recipe)
    fields.pop("author", None)
    return fields


def same_content(a, b):
    if _content_without_author(a) != _content_without_author(b):
        return False
    return not author_changed(a, b)


def as_lines(value):
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if not str(value).strip():
        return []
    return [str(value)]


def build_versions(history_rows, current):
    """
    history_rows: [(recipe_json_text, archived_at), ...] oldest first.
    current: the current recipe dict, or None if the recipe was deleted.

    Returns a list of versions, oldest first. Saves that changed nothing
    are left out. Each version is a dict:
      number, recipe, saved_at, saved_by, is_current
    """
    raw = []
    for index, (recipe_text, archived_at) in enumerate(history_rows):
        raw.append({"recipe": json.loads(recipe_text), "archived_at": archived_at})
    if current is not None:
        raw.append({"recipe": current, "archived_at": None})

    versions = []
    for index, item in enumerate(raw):
        recipe = item["recipe"]
        # When it was saved: its own dateModified; otherwise the moment the
        # version before it was replaced; otherwise when it was created.
        saved_at = recipe.get("dateModified") or None
        if not saved_at and index > 0:
            saved_at = raw[index - 1]["archived_at"]
        if not saved_at:
            saved_at = recipe.get("dateCreated") or ""

        if versions and same_content(versions[-1]["recipe"], recipe):
            continue

        # Who saved it: recorded since 2026-11; before that, the first
        # version is known to be the author's
        saved_by = recipe.get("modifiedBy") or ""
        if not saved_by and index == 0:
            saved_by = recipe.get("author", "")

        versions.append({
           "recipe": recipe,
           "saved_at": saved_at,
           "saved_by": saved_by,
           "is_current": False,
        })

    for number, version in enumerate(versions, start=1):
        version["number"] = number
    if current is not None and versions:
        versions[-1]["is_current"] = True
    return versions


def word_diff(old, new):
    """Split a changed line into [(kind, text)] with kind 'same', 'removed' or 'added'."""
    old_words, new_words = old.split(" "), new.split(" ")
    parts = []
    matcher = difflib.SequenceMatcher(None, old_words, new_words, autojunk=False)
    for op, a1, a2, b1, b2 in matcher.get_opcodes():
        if op == "equal":
            parts.append(("same", " ".join(old_words[a1:a2])))
        else:
            if a2 > a1:
                parts.append(("removed", " ".join(old_words[a1:a2])))
            if b2 > b1:
                parts.append(("added", " ".join(new_words[b1:b2])))
    return parts


def list_diff(old_lines, new_lines):
    """
    Compare two lists of lines. Returns [(kind, value)] where kind is
    'same', 'removed', 'added' (value is the line) or 'changed' (value is
    a word_diff of the old and new line).
    """
    rows = []
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for op, a1, a2, b1, b2 in matcher.get_opcodes():
        if op == "equal":
            rows += [("same", line) for line in old_lines[a1:a2]]
        elif op == "delete":
            rows += [("removed", line) for line in old_lines[a1:a2]]
        elif op == "insert":
            rows += [("added", line) for line in new_lines[b1:b2]]
        else:
            # Pair lines up: similar pairs show word changes, others show as
            # a plain removal and addition.
            old_part, new_part = old_lines[a1:a2], new_lines[b1:b2]
            for i in range(max(len(old_part), len(new_part))):
                old = old_part[i] if i < len(old_part) else None
                new = new_part[i] if i < len(new_part) else None
                if old is not None and new is not None and \
                      difflib.SequenceMatcher(None, old, new).ratio() >= 0.5:
                    rows.append(("changed", word_diff(old, new)))
                else:
                    if old is not None:
                        rows.append(("removed", old))
                    if new is not None:
                        rows.append(("added", new))
    return rows


def compare(old, new):
    """
    What changed from recipe `old` to recipe `new` (old may be None for the
    first version). Returns a dict for the template:
      text:  [(label, old_value, new_value)] for changed single fields
      lists: [(label, rows, counts)] for ingredients and instructions
      other_changed: True if some other field changed
    """
    old = old or {}
    result = {"text": [], "lists": [], "other_changed": False}

    for key, label in TEXT_FIELDS:
        if key == "author":
            differs = author_changed(old, new)
        else:
            differs = old.get(key) != new.get(key)
        if old and differs:
            result["text"].append((label, old.get(key) or "", new.get(key) or ""))

    for key, label in LIST_FIELDS:
        if old:
            rows = list_diff(as_lines(old.get(key)), as_lines(new.get(key)))
        else:
            rows = [("same", line) for line in as_lines(new.get(key))]
        counts = {"added": 0, "removed": 0, "changed": 0}
        for kind, _ in rows:
            if kind in counts:
                counts[kind] += 1
        result["lists"].append((label, rows, counts))

    shown = {key for key, _ in TEXT_FIELDS + LIST_FIELDS} | IGNORED_FIELDS | {"dateCreated"}
    if old:
        keys = (set(old) | set(new)) - shown
        result["other_changed"] = any(old.get(k) != new.get(k) for k in keys)
    return result


def plural(count, word):
    if count == 1:
        return f"1 {word}"
    return f"{count} {word}s"


def summary(old, new):
    """A one-line description of what changed, for the timeline."""
    if old is None:
        return "Earliest version on record"
    changes = compare(old, new)
    parts = []
    for label, old_value, new_value in changes["text"]:
        if label == "Name":
            parts.append(f'Renamed from "{old_value}"')
        else:
            parts.append(f"{label} changed")
    for label, rows, counts in changes["lists"]:
        noun = label.lower().rstrip("s")
        for kind in ("added", "removed", "changed"):
            if counts[kind]:
                parts.append(f"{plural(counts[kind], noun)} {kind}")
    if changes["other_changed"]:
        parts.append("Other details changed")
    return "; ".join(parts) or "No visible changes"
