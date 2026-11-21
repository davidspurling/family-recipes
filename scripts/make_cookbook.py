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
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)                     # the site folder
from helpers import cookbook as builder  # noqa: E402

DEFAULT_DB = os.path.join(ROOT, "local_data", "recipe.db")
DEFAULT_PDF = os.path.join(ROOT, "static", "cookbook.pdf")
BUILD_DIR = os.path.join(ROOT, "local_data", "cookbook_build")


def download_live_db():
    """Copy the live database from the web host, using the deploy settings
    (windows/deploy.config.psd1) and WinSCP. Returns the local path."""
    settings_file = os.path.join(ROOT, "windows", "deploy.config.psd1")
    if not os.path.exists(settings_file):
        sys.exit("Missing deploy.config.psd1 - needed for --live")
    with open(settings_file, encoding="utf-8-sig") as f:
        settings = dict(re.findall(r'^\s*(\w+)\s*=\s*"([^"]*)"', f.read(), re.M))
    # where the live database is: the server's own settings (server.env)
    server_env = os.path.join(ROOT, "server.env")
    if not os.path.exists(server_env):
        sys.exit("Missing server.env - needed for --live, to find the live database")
    with open(server_env, encoding="utf-8") as f:
        remote_db = dict(re.findall(r"^\s*(RECIPE_\w+)=(.*?)\s*$", f.read(), re.M)).get("RECIPE_DB", "").strip("\"'")
    if not remote_db or not remote_db.startswith("/"):
        sys.exit("server.env needs RECIPE_DB set to the full path of the live database")
    winscp = settings.get("WinScp") or r"C:\Program Files (x86)\WinSCP\WinSCP.com"
    key_file = settings["KeyFile"].replace("~", os.path.expanduser("~"), 1)

    # WinSCP can't always see mapped network drives, so download to the
    # local temp folder and copy from there.
    temp_db = os.path.join(tempfile.gettempdir(), "recipe_cookbook_live.db")
    script = os.path.join(tempfile.gettempdir(), "recipe_cookbook_get.winscp")
    with open(script, "w", encoding="ascii") as f:
        f.write("option batch abort\noption confirm off\n"
                f'open sftp://{settings["User"]}@{settings["Host"]}/ '
                f'-hostkey="{settings["HostKey"]}" -privatekey="{key_file}"\n'
                f'get {remote_db} "{temp_db}"\nexit\n')
    try:
        print("Downloading the live database...")
        subprocess.run([winscp, f"/script={script}"], check=True, stdout=subprocess.DEVNULL)
    finally:
        os.remove(script)

    os.makedirs(BUILD_DIR, exist_ok=True)
    live_db = os.path.join(BUILD_DIR, "live.db")
    shutil.move(temp_db, live_db)
    return live_db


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
