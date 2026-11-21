#!/usr/bin/env python3
"""
Set a user's password from the server's command line - for when nobody who
can log in as an admin remembers their password. (Otherwise, an admin does
this on the Users page.)

   python3 scripts/reset_password.py /path/to/recipe.db someone@example.com

It asks for the new password (it isn't shown or saved anywhere else). Run
it with the site's own Python, so the password hashing matches the site's.
"""
import getpass
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the site folder
from helpers.user_db import UserDB  # noqa: E402

MIN_PASSWORD_LENGTH = 8


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    db_path, email = sys.argv[1], sys.argv[2]
    if not os.path.isfile(db_path):
        sys.exit(f"No database at {db_path}")

    con = sqlite3.connect(db_path)
    users = UserDB(con)
    try:
        user = users.get_user(email)
        if user is None:
            print(f"No user with email {email}. The users are:")
            for u in users.get_users():
                print(f"   {u['email']}  ({u['name']}, {u['role']})")
            sys.exit(1)

        password = getpass.getpass(f"New password for {user['name']} ({user['role']}): ")
        if len(password) < MIN_PASSWORD_LENGTH:
            sys.exit(f"Use at least {MIN_PASSWORD_LENGTH} characters - nothing changed.")
        if getpass.getpass("Again: ") != password:
            sys.exit("The passwords don't match - nothing changed.")
        users.update_password(user['email'], password)
        users.clear_login_failures(user['email'])
        print(f"Password changed for {user['email']}." +
              ("" if user['active'] else " Note: this account is deactivated."))
    finally:
        con.close()


if __name__ == "__main__":
    main()
