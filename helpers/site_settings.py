"""
Site settings kept in the database: the site name, the home page welcome
line, and whether recipe pages have scale buttons, the Exact/Smart
choice and the nutrition estimate (changed on the Site Settings page);
and the printable cookbook's title page (changed on the Printable
Cookbook page).

They live in site_settings_tbl, one row per setting, with the value as JSON.
A new database gets the starting values from config (the setup page then
asks for the site name and welcome line).

load() and save() take an open database connection (con).
"""
import json
import sqlite3

import config

KEYS = ("site_name", "home_intro", "scaling_on", "smart_scaling_on", "nutrition_on", "cookbook_title",
        "cookbook_subtitle", "cookbook_dedication")


def starting_values():
    return {"site_name": config.STARTING_SITE_NAME, "home_intro": config.STARTING_HOME_INTRO,
            "scaling_on": True, "smart_scaling_on": True, "nutrition_on": True,
            "cookbook_title": "A Family Cookbook", "cookbook_subtitle": "", "cookbook_dedication": ""}


def add_missing(con):
    """Store a starting value for each setting the database doesn't have yet
    (never changes one already there)."""
    con.executemany("INSERT OR IGNORE INTO site_settings_tbl (name, value) VALUES (?, ?)",
                    [(key, json.dumps(value)) for key, value in starting_values().items()])
    con.commit()


def load(con):
    values = starting_values()
    try:
        rows = con.execute("SELECT name, value FROM site_settings_tbl").fetchall()
    except sqlite3.OperationalError:          # no table yet
        return values
    for name, value in rows:
        if name in KEYS:
            try:
                values[name] = json.loads(value)
            except ValueError:
                pass                            # keep the starting value
    return values


def save(con, **values):
    unknown = set(values) - set(KEYS)
    if unknown:
        raise ValueError(f"unknown site setting(s): {', '.join(sorted(unknown))}")
    with con:
        con.executemany("INSERT OR REPLACE INTO site_settings_tbl (name, value) VALUES (?, ?)",
                        [(key, json.dumps(value)) for key, value in values.items()])
