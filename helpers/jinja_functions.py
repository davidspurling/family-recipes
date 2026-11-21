from flask import g

from helpers import request_db


def get_user_name(user_email):
    """Display name for a recipe's author, or "" if they're not a user.
    The names are read once per page, however many authors it shows."""
    if "user_names" not in g:
        con = request_db.connection()
        g.user_names = dict(con.execute("SELECT user_email, user_name FROM users"))
    return g.user_names.get(user_email, "")
