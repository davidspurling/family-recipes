"""
The printable cookbook (PDF): a title page, contents, a divider page for each
category, then the recipes.

Built from the site (Admin > Printable Cookbook - only when an admin presses
"Rebuild now"), or on a PC with windows/make_cookbook.bat. The layout is
cookbook_layout/cookbook.html and cookbook.css.

WeasyPrint makes the PDF: the Python package where it works (Linux servers,
Docker), otherwise tools/weasyprint/weasyprint.exe (Windows).

A build takes a minute or more - longer than a web page may take - so the
site runs this file as a separate background program, from the site folder:
   python -m helpers.cookbook --db <database> --out <pdf> --log <activity log> --by <email>
Next to the PDF it keeps:
   <pdf>.building   while a build is running (so only one runs at a time)
   <pdf>.json       about the last build: when, how many recipes, any error,
                    and a fingerprint of the recipes in it (to tell what's
                    changed since)
"""
import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import logging
import math
import os
import pathlib
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date, datetime

from jinja2 import Environment, FileSystemLoader, select_autoescape

from helpers import categories, recipe_lines, site_settings
from helpers.user_db import name_to_show

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAYOUT_DIR = os.path.join(ROOT, "cookbook_layout")
# The site's one set of colors, shared with the web pages and recipe cards
COLORS_CSS = os.path.join(ROOT, "static", "css", "colors.css")
WEASYPRINT_EXE = os.path.join(ROOT, "tools", "weasyprint", "weasyprint.exe")

# A build still marked as running after this long has died (server restart,
# out of memory): another can start
STALE_AFTER = 15 * 60


class BuildError(Exception):
    pass


# ---------------------------------------------------------------- the recipes
def lines(value):
    if not value:
        return []
    if isinstance(value, str):
        value = [value]
    return [re.sub(r"\s+", " ", str(v)).strip() for v in value if str(v).strip()]


def items(value):
    """Section headings are marked the same way as on the website."""
    return recipe_lines.items(lines(value))


def wrapped_lines(texts, chars_per_line):
    """About how many printed lines these texts take, each wrapped to the width."""
    total = 0
    for text in texts:
        total += math.ceil(len(text) / chars_per_line)
    return total


# A Letter page with these margins holds about 46 lines of recipe text.
# Recipes estimated to need more than this get the "long" layout: a fresh
# page, ingredients in two columns across the top, and directions that may
# continue onto the next page (between steps, never mid-step).
LONG_RECIPE_LINES = 40


def is_long(ingredients, directions, story=""):
    # Ingredients (narrow column) and directions (wide column) sit side by
    # side, so the taller of the two counts; list items have a little space
    # between them
    ingredient_lines = wrapped_lines([i["text"] for i in ingredients], 34) + len(ingredients) * 0.1
    direction_lines = wrapped_lines([d["text"] for d in directions], 62) + len(directions) * 0.3
    side_by_side = max(ingredient_lines, direction_lines)

    # The story runs across the page, plus a line of space below it
    paragraphs = [p for p in story.splitlines() if p.strip()]
    story_lines = wrapped_lines(paragraphs, 95)
    if story:
        story_lines += 1

    title_and_headings = 4
    return side_by_side + story_lines + title_and_headings > LONG_RECIPE_LINES


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def load_sections(db_path):
    """The book's contents: one section per category, in the site's order."""
    con = sqlite3.connect(db_path)
    try:
        names = {email.lower(): name for email, name in con.execute("SELECT user_email, user_name FROM users")}
        rows = con.execute("SELECT recipe_id, recipe_json FROM recipe_tbl")
        recipes = [(rid, json.loads(text)) for rid, text in rows]
        listed = categories.names(con)
    finally:
        con.close()

    by_category = {}
    for recipe_id, r in recipes:
        author = (r.get("author") or "").strip()
        ingredients = items(r.get("recipeIngredient"))
        directions = items(r.get("recipeInstruction"))
        story = (r.get("story") or "").strip()
        by_category.setdefault(r.get("recipeCategory") or "Other", []).append({
           "anchor": "r-" + recipe_id,
           "name": (r.get("name") or "Untitled").strip(),
           "author": name_to_show(author, names.get(author.lower())),
           "story": story,
           "ingredients": ingredients,
           "directions": directions,
           "long": is_long(ingredients, directions, story),
        })

    # Categories in the site's order, then any others alphabetically
    others = sorted(c for c in by_category if c not in listed)
    sections = []
    for name in listed + others:
        if name not in by_category:
            continue                     # no recipes in it
        recipes = sorted(by_category[name], key=recipe_sort_key)
        sections.append({"name": name, "anchor": "c-" + slug(name), "recipes": recipes})
    return sections


def recipe_sort_key(recipe):
    """Recipes in a category go in name order, ignoring capitals."""
    return recipe["name"].lower()


def title_page(db_path):
    """The title page's wording, set on the Printable Cookbook admin page."""
    con = sqlite3.connect(db_path)
    try:
        s = site_settings.load(con)
    finally:
        con.close()
    return {"title": s["cookbook_title"], "subtitle": s["cookbook_subtitle"],
            "dedication": s["cookbook_dedication"]}


def recipe_count(sections):
    return sum(len(s["recipes"]) for s in sections)


# ---------------------------------------------------------------- what's changed
def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def fingerprint(sections, words):
    """A short summary of everything printed in the book, kept with each build:
    a digest of each recipe (with its category), the category order, and a
    digest of the title page."""
    recipes = {}
    for section in sections:
        for recipe in section["recipes"]:
            recipes[recipe["anchor"]] = _digest([section["name"], recipe])
    return {
       "recipes": recipes,
       "order": [section["name"] for section in sections],
       "title_page": _digest(words),
    }


def changes_since(old, sections, words):
    """How many changes there are compared with the book's fingerprint: each
    recipe added, edited or deleted, plus the category order and title page."""
    new = fingerprint(sections, words)
    changes = 0

    before = old.get("recipes", {})
    now = new["recipes"]
    for anchor in set(before) | set(now):
        if before.get(anchor) != now.get(anchor):
            changes += 1

    # Categories moved around. (A category gaining its first recipe, or
    # losing its last, is already counted with that recipe, so compare only
    # the categories in both.)
    order_before = old.get("order") or []
    order_now = new["order"]
    in_both_before = [c for c in order_before if c in order_now]
    in_both_now = [c for c in order_now if c in order_before]
    if in_both_before != in_both_now:
        changes += 1

    if old.get("title_page") != new["title_page"]:
        changes += 1
    return changes


# ---------------------------------------------------------------- making the PDF
def render_html(sections, words, one_per_page=False, css_href="cookbook.css"):
    env = Environment(loader=FileSystemLoader(LAYOUT_DIR), autoescape=select_autoescape(["html"]))
    # a full file address, so it's found wherever the HTML is (a build, or a preview file)
    colors_href = pathlib.Path(COLORS_CSS).as_uri()
    return env.get_template("cookbook.html").render(
       colors_href=colors_href, css_href=css_href, year=date.today().year, sections=sections,
       recipe_count=recipe_count(sections), one_per_page=one_per_page, **words)


def _weasyprint_package():
    """The WeasyPrint Python package, or None where it can't run (on Windows
    it installs but needs graphics libraries that aren't there)."""
    if importlib.util.find_spec("weasyprint") is None:
        return None
    try:
        with contextlib.redirect_stdout(io.StringIO()):     # its "can't load" banner
            import weasyprint
    except (ImportError, OSError):
        return None
    return weasyprint


def can_build():
    """Whether WeasyPrint is here - without loading it (it's large)."""
    return importlib.util.find_spec("weasyprint") is not None or os.path.exists(WEASYPRINT_EXE)


def write_pdf(html, out_path):
    weasyprint = _weasyprint_package()
    if weasyprint:
        logging.getLogger("weasyprint").setLevel(logging.ERROR)   # not every unused CSS rule
        weasyprint.HTML(string=html, base_url=LAYOUT_DIR + os.sep).write_pdf(out_path)
        return
    if not os.path.exists(WEASYPRINT_EXE):
        raise BuildError("WeasyPrint isn't installed on this computer")
    with tempfile.TemporaryDirectory() as folder:
        html_path = os.path.join(folder, "cookbook.html")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(html)
        done = subprocess.run([WEASYPRINT_EXE, "--base-url", LAYOUT_DIR + os.sep, html_path, out_path],
                              capture_output=True, text=True, errors="replace")
    if done.returncode != 0:
        last = (done.stderr.strip().splitlines() or ["no message"])[-1]
        raise BuildError(f"WeasyPrint failed: {last}")


def build(db_path, out_path, one_per_page=False, sample=False):
    """Make the PDF. The new file replaces the old one only once it's
    complete, so the site never serves half a book. Returns what was built."""
    started = time.monotonic()
    sections = load_sections(db_path)
    if sample:
        sections = sections[:2]
    words = title_page(db_path)
    html = render_html(sections, words, one_per_page)

    folder = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(folder, exist_ok=True)
    temp = out_path + ".new"
    try:
        write_pdf(html, temp)
        os.replace(temp, out_path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)
    return {"recipes": recipe_count(sections), "bytes": os.path.getsize(out_path),
            "seconds": round(time.monotonic() - started),
            "fingerprint": fingerprint(sections, words)}


# ---------------------------------------------------------------- building in the background
def _lock_path(pdf):
    return pdf + ".building"


def _status_path(pdf):
    return pdf + ".json"


def _now():
    return datetime.now().isoformat(timespec="seconds")


def last_build(pdf):
    """What's known about the last build here (or {} if none)."""
    try:
        with open(_status_path(pdf), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_status(pdf, status):
    temp = _status_path(pdf) + ".new"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(status, f)
    os.replace(temp, _status_path(pdf))


def building(pdf):
    """The build in progress - {"started": ..., "by": ...} - or None. A build
    that has been "running" too long died: it's recorded as failed."""
    lock = _lock_path(pdf)
    try:
        age = time.time() - os.path.getmtime(lock)
        with open(lock, encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        return None
    if age > STALE_AFTER:
        _finish_failed(pdf, "The build stopped without finishing (the server may have restarted)")
        with contextlib.suppress(OSError):
            os.remove(lock)
        return None
    return info


def start(db_path, pdf, log_file, by):
    """Start a build in the background. False if one is already running."""
    if building(pdf):
        return False
    os.makedirs(os.path.dirname(os.path.abspath(pdf)), exist_ok=True)
    try:
        fd = os.open(_lock_path(pdf), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660)
    except FileExistsError:
        return False                           # another page started one just now
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"started": _now(), "by": by}, f)
    try:
        process = subprocess.Popen(
           [sys.executable, "-m", "helpers.cookbook", "--db", db_path, "--out", pdf,
            "--log", log_file, "--by", by],
           cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
           start_new_session=True)            # keeps going if the web server restarts
    except OSError:
        os.remove(_lock_path(pdf))
        raise
    # collect its exit status when it ends, so it doesn't linger as a "zombie"
    threading.Thread(target=process.wait, daemon=True).start()
    return True


def _log(log_file, message):
    if not log_file:
        return
    with contextlib.suppress(OSError):
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {'COOKBOOK':<8} {message}\n")


def _finish_failed(pdf, error):
    status = last_build(pdf)
    status.update(error=error, failed=_now())
    _save_status(pdf, status)


def file_size(n):
    """A file size for people: "4.1 MB" or "722 KB"."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} MB"
    return f"{max(1, n // 1000)} KB"


def run_background_build(db_path, pdf, log_file, by):
    try:
        try:
            result = build(db_path, pdf)
        except Exception as e:
            if isinstance(e, BuildError):
                error = str(e)                            # already a plain message
            else:
                error = f"{type(e).__name__}: {e}"         # unexpected: say what kind
            _finish_failed(pdf, error)
            _log(log_file, f"build by {by} failed - {error}")
            return 1
        _save_status(pdf, dict(result, built=_now(), by=by))
        _log(log_file, f"built by {by} - {result['recipes']} recipes, "
                       f"{file_size(result['bytes'])}, {result['seconds']} s")
        return 0
    finally:
        with contextlib.suppress(OSError):
            os.remove(_lock_path(pdf))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the cookbook PDF (run by the site)")
    parser.add_argument("--db", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--log", default="")
    parser.add_argument("--by", default="")
    args = parser.parse_args()
    sys.exit(run_background_build(args.db, args.out, args.log, args.by))
