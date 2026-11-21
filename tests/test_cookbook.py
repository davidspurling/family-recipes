"""
Printable cookbook: the download link, the Admin > Printable Cookbook
page (title page, rebuilding, what's changed), the book's contents and
HTML, and a real PDF build where WeasyPrint is available.
"""
import contextlib
import json
import os
import re
import sys
import time
import zlib

import pytest

import app as app_module
import config
from helpers import cookbook, site_settings
from conftest import ADMIN, ALICE, BOB, CAKE, PROJECT_ROOT, SOUP, flashes, login_as

sys.path.insert(0, os.path.join(PROJECT_ROOT, "scripts"))
import make_cookbook  # noqa: E402


@pytest.fixture
def pdf(tmp_path, monkeypatch):
    """Where the site keeps the cookbook it builds (none uploaded from a PC)."""
    path = tmp_path / "data" / "cookbook.pdf"
    path.parent.mkdir()
    monkeypatch.setattr(config, "COOKBOOK_PDF", str(path))
    monkeypatch.setattr(app_module, "PC_COOKBOOK_PDF", str(tmp_path / "static" / "cookbook.pdf"))
    return path


@pytest.fixture
def admin(client, pdf):
    login_as(client, ADMIN)
    return client


@pytest.fixture
def started(monkeypatch):
    """Builds that would start: recorded instead of run."""
    calls = []

    class FakeProcess:
        def wait(self):
            return 0

    def fake_popen(command, **kwargs):
        calls.append(command)
        return FakeProcess()

    monkeypatch.setattr(cookbook.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(cookbook, "can_build", lambda: True)
    return calls


def page(client):
    return client.get("/cookbook_settings").data.decode()


def build_here(db_path, pdf):
    """A book "built" by the site, without WeasyPrint."""
    def fake_pdf(html, out):
        with open(out, "wb") as f:
            f.write(b"%PDF-1.7 " + html.encode("utf-8"))
    original = cookbook.write_pdf
    cookbook.write_pdf = fake_pdf
    try:
        assert cookbook.run_background_build(db_path, str(pdf), "", ADMIN) == 0
    finally:
        cookbook.write_pdf = original


# ------------------------------------------------------------ the download link
def test_no_pdf_means_no_link_and_a_message(client, pdf):
    assert "Printable Cookbook" not in client.get("/").data.decode()
    assert client.get("/cookbook").location.endswith("/")
    assert "The cookbook isn't available yet" in flashes(client)


def test_pdf_is_linked_and_downloaded(client, pdf):
    pdf.write_bytes(b"%PDF-1.7 test")
    assert "Printable Cookbook" in client.get("/").data.decode()
    response = client.get("/cookbook")
    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data == b"%PDF-1.7 test"
    assert "A Family Cookbook.pdf" in response.headers["Content-Disposition"]      # the book's title
    response.close()


def test_the_newer_of_site_and_pc_copies_is_served(client, pdf):
    pc = app_module.PC_COOKBOOK_PDF
    os.makedirs(os.path.dirname(pc))
    with open(pc, "wb") as f:
        f.write(b"from the PC")
    pdf.write_bytes(b"from the site")
    os.utime(pc, (time.time() - 3600,) * 2)
    response = client.get("/cookbook")
    assert response.data == b"from the site"
    response.close()
    os.utime(pc, (time.time() + 60,) * 2)
    response = client.get("/cookbook")
    assert response.data == b"from the PC"
    response.close()


# ------------------------------------------------------------ the admin page
def test_admins_only(client, pdf):
    assert "cookbook_settings" not in client.get("/").data.decode()
    assert client.get("/cookbook_settings").location.endswith("/login")
    login_as(client, ALICE)
    assert client.get("/cookbook_settings").location.endswith("/")
    assert "Must be an admin to build the cookbook" in flashes(client)
    client.post("/cookbook_settings", data={"action": "build"})
    assert not os.path.exists(str(pdf) + ".building")
    login_as(client, ADMIN)
    assert "/cookbook_settings" in client.get("/").data.decode()          # in the Admin menu


def test_no_book_yet(admin, started):
    html = page(admin)
    assert "no cookbook yet" in html
    assert 'value="build"' in html


def test_without_weasyprint_the_button_is_replaced(admin, monkeypatch):
    monkeypatch.setattr(cookbook, "can_build", lambda: False)
    html = page(admin)
    assert 'value="build"' not in html and "WeasyPrint isn't installed" in html
    admin.post("/cookbook_settings", data={"action": "build"})
    assert "This server can't build the cookbook: WeasyPrint isn't installed" in flashes(admin)


def test_rebuild_starts_one_build_in_the_background(admin, started, pdf, db_path):
    admin.post("/cookbook_settings", data={"action": "build"})
    assert "Building the cookbook - this takes a minute or two" in flashes(admin)
    assert len(started) == 1
    command = started[0]
    assert command[1:3] == ["-m", "helpers.cookbook"]
    assert command[command.index("--db") + 1] == db_path
    assert command[command.index("--out") + 1] == str(pdf)
    assert command[command.index("--by") + 1] == ADMIN

    html = page(admin)
    assert "Building&hellip;" in html and 'value="build"' not in html and "location.replace" in html

    admin.post("/cookbook_settings", data={"action": "build"})            # pressed again
    assert "The cookbook is already being built" in flashes(admin)
    assert len(started) == 1


def test_a_build_that_died_lets_another_start(admin, started, pdf):
    admin.post("/cookbook_settings", data={"action": "build"})
    old = time.time() - cookbook.STALE_AFTER - 60
    os.utime(str(pdf) + ".building", (old, old))
    html = page(admin)
    assert "didn't finish" in html and "stopped without finishing" in html
    assert 'value="build"' in html
    admin.post("/cookbook_settings", data={"action": "build"})
    assert len(started) == 2


def test_finished_build_is_recorded_and_logged(admin, pdf, db_path, tmp_path):
    log = tmp_path / "activity.log"
    open(str(pdf) + ".building", "w").write('{"started": "2026-11-16T10:00:00", "by": "x"}')

    def fake_pdf(html, out):
        open(out, "wb").write(b"%PDF " + b"x" * 5000)
    original, cookbook.write_pdf = cookbook.write_pdf, fake_pdf
    try:
        assert cookbook.run_background_build(db_path, str(pdf), str(log), ADMIN) == 0
    finally:
        cookbook.write_pdf = original

    assert not os.path.exists(str(pdf) + ".building")
    assert not os.path.exists(str(pdf) + ".new")
    status = cookbook.last_build(str(pdf))
    assert status["recipes"] == 3 and status["by"] == ADMIN and "error" not in status
    assert f"COOKBOOK built by {ADMIN} - 3 recipes, 5 KB" in log.read_text(encoding="utf-8")

    html = page(admin)
    assert "3 recipes" in html and "5 KB" in html
    assert "Up to date" in html and "Out of date" not in html


def test_failed_build_keeps_the_old_book(admin, pdf, db_path, tmp_path):
    build_here(db_path, pdf)
    log = tmp_path / "activity.log"

    def broken(html, out):
        open(out, "wb").write(b"half a book")
        raise cookbook.BuildError("WeasyPrint failed: out of memory")
    original, cookbook.write_pdf = cookbook.write_pdf, broken
    try:
        assert cookbook.run_background_build(db_path, str(pdf), str(log), ADMIN) == 1
    finally:
        cookbook.write_pdf = original

    assert pdf.read_bytes().startswith(b"%PDF-1.7")                  # the old one
    assert not os.path.exists(str(pdf) + ".new")
    assert not os.path.exists(str(pdf) + ".building")
    assert "build by admin@example.com failed - WeasyPrint failed: out of memory" in log.read_text(encoding="utf-8")
    html = page(admin)
    assert "WeasyPrint failed: out of memory" in html
    assert "The previous cookbook is still available" in html


def test_out_of_date_counts_changes_since_the_build(admin, pdf, db_path, db):
    build_here(db_path, pdf)
    assert "Up to date" in page(admin)

    # an edit, a new recipe, a deleted one, and a comment (not in the book)
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.name', 'Fudge Cake') "
               "WHERE recipe_id = ?", (CAKE,))
    db.execute("INSERT INTO recipe_tbl VALUES ('recipe-new', ?)", (json.dumps(
        {"name": "Toast", "recipeCategory": "Breakfast", "author": BOB}),))
    db.execute("DELETE FROM recipe_tbl WHERE recipe_id = ?", (SOUP,))
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.comment', json('[{\"text\": \"yum\"}]')) "
               "WHERE recipe_id = 'recipe-bread'")
    db.commit()
    assert "Out of date: 3 changes since it was built" in page(admin)

    site_settings.save(db, cookbook_title="Our Cookbook")
    assert "Out of date: 4 changes" in page(admin)


def test_pc_built_copy_is_described(admin, pdf):
    pc = app_module.PC_COOKBOOK_PDF
    os.makedirs(os.path.dirname(pc))
    open(pc, "wb").write(b"%PDF from the PC")
    html = page(admin)
    assert "built on a PC and uploaded" in html
    assert "Out of date" not in html and "Up to date" not in html


# ------------------------------------------------------------ title page
def test_title_page_is_saved_and_logged(admin, db_path):
    assert 'value="A Family Cookbook"' in page(admin)
    admin.post("/cookbook_settings", data={"action": "save", "cookbook_title": "  The   Smith Kitchen ",
                                        "cookbook_subtitle": "Recipes from home",
                                        "cookbook_dedication": "For Gran"})
    assert "Saved the title page - rebuild the cookbook to use it" in flashes(admin)
    assert cookbook.title_page(db_path) == {"title": "The Smith Kitchen", "subtitle": "Recipes from home",
                                           "dedication": "For Gran"}
    admin.post("/cookbook_settings", data={"action": "save", "cookbook_title": "The Smith Kitchen",
                                        "cookbook_subtitle": "Recipes from home",
                                        "cookbook_dedication": "For Gran"})
    assert "Nothing changed" in flashes(admin)


@pytest.mark.parametrize("form, message", [
    ({"cookbook_title": " "}, "Give the cookbook a title"),
    ({"cookbook_title": "x" * 81}, "That's too long for the title page"),
    ({"cookbook_title": "Ok", "cookbook_dedication": "x" * 301}, "That's too long for the title page"),
])
def test_title_page_problems(admin, db_path, form, message):
    admin.post("/cookbook_settings", data=dict(form, action="save"))
    assert message in flashes(admin)
    assert cookbook.title_page(db_path)["title"] == "A Family Cookbook"


# ------------------------------------------------------------ the book's contents
def test_sections_follow_site_category_order(db_path):
    names = [s["name"] for s in cookbook.load_sections(db_path)]
    assert names == ["Breads And Rolls", "Desserts", "Soups"]


def test_recipes_sorted_and_authors_named(db, db_path):
    db.execute("INSERT INTO recipe_tbl VALUES (?, ?)", ("recipe-apple", json.dumps({
        "name": "apple pie", "recipeCategory": "Desserts", "author": BOB,
        "recipeIngredient": ["***Crust***", "flour", "  "], "recipeInstruction": ["Bake  it.\n"]})))
    db.commit()
    desserts = [s for s in cookbook.load_sections(db_path) if s["name"] == "Desserts"][0]
    assert [r["name"] for r in desserts["recipes"]] == ["apple pie", "Chocolate Cake"]
    apple, cake = desserts["recipes"]
    assert apple["author"] == "Bob" and cake["author"] == "Alice"
    assert apple["ingredients"] == [{"heading": True, "text": "Crust"}, {"heading": False, "text": "flour"}]
    assert apple["directions"] == [{"heading": False, "text": "Bake it."}]
    assert not apple["long"]


def test_unknown_email_author_is_left_off(db, db_path):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.author', 'gone@example.com') "
               "WHERE recipe_id = ?", (CAKE,))
    db.commit()
    cake = cookbook.load_sections(db_path)[1]["recipes"][0]
    assert cake["author"] == ""


def test_html_has_title_page_contents_dividers_and_escaping(db, db_path):
    db.execute("UPDATE recipe_tbl SET recipe_json = json_set(recipe_json, '$.name', 'Mac & <Cheese>') "
               "WHERE recipe_id = ?", (CAKE,))
    db.commit()
    site_settings.save(db, cookbook_title="Smith & Sons", cookbook_dedication="For Gran")
    html = cookbook.render_html(cookbook.load_sections(db_path), cookbook.title_page(db_path))
    assert html.count('class="divider"') == 3
    assert f'href="#r-{CAKE}"' in html and f'id="r-{CAKE}"' in html
    assert "Mac &amp; &lt;Cheese&gt;" in html
    assert "<h1>Smith &amp; Sons</h1>" in html and "For Gran" in html
    assert 'href="cookbook.css"' in html


def test_pc_html_preview_links_the_layout(db_path, tmp_path, monkeypatch):
    monkeypatch.setattr(make_cookbook, "BUILD_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["make_cookbook", "--db", db_path, "--html-only"])
    make_cookbook.main()
    html = (tmp_path / "cookbook.html").read_text(encoding="utf-8")
    assert 'href="file:///' in html and "cookbook_layout/cookbook.css" in html


def test_layout_uses_the_bundled_font():
    with open(os.path.join(cookbook.LAYOUT_DIR, "cookbook.css"), encoding="utf-8") as f:
        css = f.read()
    for name in ("Regular", "Italic", "Bold", "BoldItalic"):
        assert f'url("fonts/Lora-{name}.ttf")' in css
        assert os.path.exists(os.path.join(cookbook.LAYOUT_DIR, "fonts", f"Lora-{name}.ttf"))
    assert "Georgia, serif" in css and css.count('"Lora"') >= 5


# ------------------------------------------------------------ a real PDF
def weasyprint_works():
    return cookbook._weasyprint_package() is not None or os.path.exists(cookbook.WEASYPRINT_EXE)


@pytest.mark.skipif(not weasyprint_works(), reason="WeasyPrint isn't installed here")
def test_real_pdf_uses_lora(db_path, tmp_path):
    out = tmp_path / "book.pdf"
    result = cookbook.build(db_path, str(out), sample=True)
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and result["recipes"] == 2
    # the font is embedded (its name is inside the compressed parts)
    unpacked = data
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", data, re.S):
        with contextlib.suppress(zlib.error):
            unpacked += zlib.decompressobj().decompress(stream)
    assert b"Lora" in unpacked


def test_cookbook_is_kept_next_to_the_database(monkeypatch, tmp_path):
    import importlib
    monkeypatch.setenv("RECIPE_DB", str(tmp_path / "db" / "recipe.db"))
    try:
        assert importlib.reload(config).COOKBOOK_PDF == str(tmp_path / "db" / "cookbook.pdf")
    finally:
        monkeypatch.delenv("RECIPE_DB")
        importlib.reload(config)


def test_a_folder_it_cant_write_to_is_reported(admin, monkeypatch):
    monkeypatch.setattr(cookbook, "can_build", lambda: True)

    def refused(*args):
        raise PermissionError(13, "Permission denied", "/somewhere")
    monkeypatch.setattr(cookbook, "start", refused)
    response = admin.post("/cookbook_settings", data={"action": "build"})
    assert response.status_code == 302
    assert any("Couldn't start building the cookbook" in m for m in flashes(admin))
