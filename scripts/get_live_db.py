"""
Download a fresh copy of the live database into local_data/recipe.db.

   windows/get_live_db.bat

Uses the deploy settings (windows/deploy.config.psd1, server.env) and
WinSCP, like deploy. The new copy must pass SQLite's integrity check before
it replaces local_data/recipe.db; the old copy is kept in local_data/backups,
named by the date and time it was downloaded. Runs on a PC only (never deployed).
"""
import datetime
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL_DB = os.path.join(ROOT, "local_data", "recipe.db")
BACKUP_DIR = os.path.join(ROOT, "local_data", "backups")
BUILD_DIR = os.path.join(ROOT, "local_data", "cookbook_build")


def download_live_db():
    """Copy the live database from the web host, using the deploy settings
    (windows/deploy.config.psd1) and WinSCP. Returns the local path."""
    settings_file = os.path.join(ROOT, "windows", "deploy.config.psd1")
    if not os.path.exists(settings_file):
        sys.exit("Missing deploy.config.psd1 - needed to reach the live site")
    with open(settings_file, encoding="utf-8-sig") as f:
        settings = dict(re.findall(r'^\s*(\w+)\s*=\s*"([^"]*)"', f.read(), re.M))
    # where the live database is: the server's own settings (server.env)
    server_env = os.path.join(ROOT, "server.env")
    if not os.path.exists(server_env):
        sys.exit("Missing server.env - needed to find the live database")
    with open(server_env, encoding="utf-8") as f:
        remote_db = dict(re.findall(r"^\s*(RECIPE_\w+)=(.*?)\s*$", f.read(), re.M)).get("RECIPE_DB", "").strip("\"'")
    if not remote_db or not remote_db.startswith("/"):
        sys.exit("server.env needs RECIPE_DB set to the full path of the live database")
    winscp = settings.get("WinScp") or r"C:\Program Files (x86)\WinSCP\WinSCP.com"
    key_file = settings["KeyFile"].replace("~", os.path.expanduser("~"), 1)
    # Without the key WinSCP can crash instead of saying why: check first
    if not os.path.exists(key_file):
        sys.exit("SSH key file not found (KeyFile in deploy.config.psd1) - copy it to this PC")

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


def check_db(path):
    """Stop if the database fails SQLite's integrity check. Returns the
    number of recipes."""
    conn = sqlite3.connect(path)
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        recipes = conn.execute("SELECT COUNT(*) FROM recipe_tbl").fetchone()[0]
    finally:
        conn.close()
    if result != "ok":
        sys.exit(f"Integrity check failed: {result}\n"
                 f"local_data/recipe.db is unchanged; the download is in {path}")
    return recipes


def keep_old_copy():
    """Move the current local copy to local_data/backups, named by its date.
    Returns the backup path, or None if there was no local copy."""
    if not os.path.exists(LOCAL_DB):
        return None
    modified = datetime.datetime.fromtimestamp(os.path.getmtime(LOCAL_DB))
    backup = os.path.join(BACKUP_DIR, f"recipe_{modified:%Y-%m-%d_%H%M}.db")
    if os.path.exists(backup):
        sys.exit(f"{backup} already exists - move it away first")
    os.makedirs(BACKUP_DIR, exist_ok=True)
    shutil.move(LOCAL_DB, backup)
    return backup


def main():
    new_db = download_live_db()
    recipes = check_db(new_db)
    backup = keep_old_copy()
    shutil.move(new_db, LOCAL_DB)
    print(f"local_data/recipe.db updated: integrity ok, {recipes} recipes.")
    if backup:
        print(f"Old copy kept as {os.path.relpath(backup, ROOT)}")


if __name__ == "__main__":
    main()
