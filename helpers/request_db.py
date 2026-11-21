"""
The database connection for the page being made.

connection() opens it the first time the page needs it; every later use on
the same page gets the same connection. app.py calls close() when the page
is done (also when it failed, which throws away anything not committed).
"""
import sqlite3

from flask import g

import config


def connection():
    if "db" not in g:
        g.db = sqlite3.connect(config.DB_PATH)
    return g.db


def close(error=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()
