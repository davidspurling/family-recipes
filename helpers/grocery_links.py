"""
Each person's link to their OurGroceries account (account menu > OurGroceries):
the sign-in OurGroceries gave back and the shopping list checked
ingredients go to. Never their OurGroceries password.

Functions take an open database connection (the caller closes it).
"""
from datetime import datetime


def get(con, user_email):
    """This person's link as a dict, or None if they haven't linked one."""
    row = con.execute(
        "SELECT og_email, auth, team_id, list_id, list_name FROM grocery_link_tbl "
        "WHERE user_email = ? COLLATE NOCASE", (user_email,)).fetchone()
    if row is None:
        return None
    return {"og_email": row[0], "auth": row[1], "team_id": row[2], "list_id": row[3], "list_name": row[4]}


def save_sign_in(con, user_email, og_email, auth, team_id):
    """Link (or re-link) this person's account. A list chosen before is kept."""
    with con:
        con.execute(
            "INSERT INTO grocery_link_tbl (user_email, og_email, auth, team_id, linked_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (user_email) DO UPDATE SET og_email = excluded.og_email, auth = excluded.auth, "
            "team_id = excluded.team_id, linked_at = excluded.linked_at",
            (user_email.lower(), og_email, auth, team_id, datetime.now().isoformat(timespec="seconds")))


def choose_list(con, user_email, list_id, list_name):
    with con:
        con.execute("UPDATE grocery_link_tbl SET list_id = ?, list_name = ? WHERE user_email = ? COLLATE NOCASE",
                    (list_id, list_name, user_email))


def remove(con, user_email):
    with con:
        con.execute("DELETE FROM grocery_link_tbl WHERE user_email = ? COLLATE NOCASE", (user_email,))
