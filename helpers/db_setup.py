"""
Database setup.

init_db() runs database/schema.sql, which only creates tables, indexes and
triggers that are missing. On a new install that makes the whole database;
on an existing one it changes nothing (or adds a table a newer version of
the site needs). It also:
  - stores starting values for any site settings the database doesn't have
  - adds the starting list of recipe categories if there isn't one
  - wraps any old, weak MD5 password hashes in a modern hash (user_db.py)
"""
import os
import sqlite3

from helpers import categories, site_settings, user_db

SCHEMA_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "database", "schema.sql")


def init_db(db_path):
    folder = os.path.dirname(os.path.abspath(db_path))
    os.makedirs(folder, exist_ok=True)
    with open(SCHEMA_FILE, encoding="utf-8") as f:
        schema = f.read()
    con = sqlite3.connect(db_path)
    try:
        con.executescript(schema)
        site_settings.add_missing(con)
        categories.add_starting_list(con)
        user_db.wrap_old_md5_hashes(con)
    finally:
        con.close()


def user_count(con):
    try:
        return con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    except sqlite3.OperationalError:     # no users table yet
        return 0
