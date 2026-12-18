"""
Build the printable family cookbook (PDF) on this PC.

The site can build it too (Admin > Printable Cookbook) - this is for when
the server can't, or to try out layout changes.

   windows/make_cookbook.bat --live           whole book from the live recipes (usual)
   windows/make_cookbook.bat                  whole book -> static/cookbook.pdf
   windows/make_cookbook.bat --sample         first two categories only, for checking the look
   windows/make_cookbook.bat --html-only      just the HTML (open it in a browser to preview)
   windows/make_cookbook.bat --one-per-page   every recipe on its own page

It reads local_data/recipe.db (or the live one with --live) and uses the
same builder as the site (helpers/cookbook.py), with the layout in
cookbook_layout/. Samples and previews go in local_data/cookbook_build/.
Deploy afterwards to upload static/cookbook.pdf; the site serves whichever
cookbook is newer - this one or one built on the site.
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)                     # the site folder
from helpers import cookbook as builder  # noqa: E402
from get_live_db import download_live_db  # noqa: E402  (same folder)

DEFAULT_DB = os.path.join(ROOT, "local_data", "recipe.db")
DEFAULT_PDF = os.path.join(ROOT, "static", "cookbook.pdf")
BUILD_DIR = os.path.join(ROOT, "local_data", "cookbook_build")


def main():
    parser = argparse.ArgumentParser(description="Build the cookbook PDF")
    parser.add_argument("--live", action="store_true", help="download the live database first")
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--out", default=DEFAULT_PDF)
    parser.add_argument("--sample", action="store_true", help="first two categories only")
    parser.add_argument("--html-only", action="store_true")
    parser.add_argument("--one-per-page", action="store_true")
    args = parser.parse_args()

    if not args.live:
        make(args)
        return
    # The live database holds everyone's email address and password hash:
    # don't leave a copy lying around afterwards
    args.db = download_live_db()
    try:
        make(args)
    finally:
        os.remove(args.db)


def make(args):
    if not os.path.exists(args.db):
        sys.exit(f"Database not found: {args.db}")
    if args.sample and args.out == DEFAULT_PDF:
        args.out = os.path.join(BUILD_DIR, "cookbook_sample.pdf")

    if args.html_only:
        sections = builder.load_sections(args.db)
        if args.sample:
            sections = sections[:2]
        css = Path(builder.LAYOUT_DIR, "cookbook.css").as_uri()
        html = builder.render_html(sections, builder.title_page(args.db), args.one_per_page, css_href=css)
        os.makedirs(BUILD_DIR, exist_ok=True)
        html_path = os.path.join(BUILD_DIR, "cookbook.html")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"HTML written: {html_path}")
        return

    print("Making PDF (this can take a minute)...")
    try:
        result = builder.build(args.db, args.out, one_per_page=args.one_per_page, sample=args.sample)
    except builder.BuildError as e:
        sys.exit(f"{e}\nOn Windows, download weasyprint-windows-onefile.zip from "
                 r"https://github.com/Kozea/WeasyPrint/releases and put weasyprint.exe in tools\weasyprint")
    print(f"PDF written: {args.out} ({result['recipes']} recipes, {result['seconds']} s)")


if __name__ == "__main__":
    main()
