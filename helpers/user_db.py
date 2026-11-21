"""
Users, passwords and failed logins in the database.
"""
import hashlib
import hmac
import re
import time

from werkzeug.security import check_password_hash, generate_password_hash

# Passwords saved before 2026-11 were unsalted MD5 (32 hex characters).
# MD5 is far too quick to crack, so the site wraps any it finds in a modern
# hash at startup ("md5+" then a scrypt hash OF the MD5 hash). The person's
# next login replaces it with an ordinary modern hash.
LEGACY_MD5 = re.compile(r"[0-9a-f]{32}")
WRAPPED_MD5 = "md5+"


def name_to_show(author, user_name):
    """What to show as a recipe's author: their name if they have an account
    (user_name), otherwise the author as typed - but never an email address."""
    if user_name:
        return user_name
    if "@" in author:
        return ""
    return author


def _md5(password):
    return hashlib.md5(password.encode("utf-8")).hexdigest()


def wrap_old_md5_hashes(con):
    """Wrap any plain MD5 password hashes in scrypt (at startup). The password
    still works; only what's stored changes."""
    for email, stored in con.execute("SELECT user_email, user_password FROM users").fetchall():
        if LEGACY_MD5.fullmatch(stored or ""):
            with con:
                # only if unchanged meanwhile (another copy of the site may be doing this too)
                con.execute("UPDATE users SET user_password = ? WHERE user_email = ? AND user_password = ?",
                            (WRAPPED_MD5 + generate_password_hash(stored), email, stored))


class UserDB:
    """Users and their passwords. Errors are raised, not swallowed, so the
    page can report them."""

    def __init__(self, connection):
        """connection: an open database connection (the caller closes it)."""
        self.connection = connection

    # ------------------------------------------------------------ passwords
    def authenticate(self, user_email, password):
        """True if the password is right. An old MD5 hash (plain or wrapped)
        is checked once, then replaced with a modern hash."""
        row = self.connection.execute(
           "SELECT user_password, user_email FROM users WHERE user_email = ? COLLATE NOCASE",
           [user_email]).fetchone()
        if row is None or not password:
            return False
        stored = row[0] or ""

        if LEGACY_MD5.fullmatch(stored):
            ok = hmac.compare_digest(stored, _md5(password))
        elif stored.startswith(WRAPPED_MD5):
            try:
                ok = check_password_hash(stored[len(WRAPPED_MD5):], _md5(password))
            except ValueError:
                return False
        else:
            try:
                return check_password_hash(stored, password)
            except ValueError:      # unrecognized hash format
                return False
        if ok:
            self.update_password(row[1], password)    # replace with an ordinary modern hash
        return ok

    def update_password(self, user_email, new_password):
        with self.connection:
            self.connection.execute("UPDATE users SET user_password = ? WHERE user_email = ?",
                                    (self.generate_hash(new_password), user_email))

    # ------------------------------------------------------------ users
    # user_active is stored as the text 'true' / 'false'.
    @staticmethod
    def _row_to_user(row):
        user = {
           'email': row[0],
           'name': row[1],
           'role': row[2],
           'active': str(row[3]).lower() in ('true', '1'),
        }
        if len(row) > 4:
            # A fingerprint of the stored password hash, kept in the login
            # cookie: when the password changes, older logins stop working
            user['stamp'] = hashlib.sha256((row[4] or "").encode("utf-8")).hexdigest()[:16]
        return user

    def get_users(self):
        rows = self.connection.execute(
           "SELECT user_email, user_name, user_role, user_active FROM users "
           "ORDER BY user_name COLLATE NOCASE").fetchall()
        return [self._row_to_user(row) for row in rows]

    def get_user(self, user_email):
        row = self.connection.execute(
           "SELECT user_email, user_name, user_role, user_active, user_password FROM users "
           "WHERE user_email = ? COLLATE NOCASE", [user_email]).fetchone()
        return self._row_to_user(row) if row else None

    def create_user(self, user_email, user_name, user_role, password):
        """Returns False if a user with that email already exists."""
        if self.get_user(user_email):
            return False
        self.connection.execute(
           "INSERT INTO users(user_email, user_name, user_role, user_password, user_active) "
           "VALUES (?, ?, ?, ?, 'true')",
           (user_email, user_name, user_role, self.generate_hash(password)))
        self.connection.commit()
        return True

    def update_user(self, user_email, user_name, user_role, active):
        self.connection.execute(
           "UPDATE users SET user_name = ?, user_role = ?, user_active = ? WHERE user_email = ?",
           (user_name, user_role, 'true' if active else 'false', user_email))
        self.connection.commit()

    def generate_hash(self, input_string):
        """A salted, slow hash (scrypt) - safe to store."""
        return generate_password_hash(input_string)

    # ------------------------------------------------------------ failed logins
    # (slow down password guessing)

    def recent_login_failures(self, user_email, minutes):
        since = time.time() - minutes * 60
        return self.connection.execute(
           "SELECT COUNT(*) FROM login_failures WHERE user_email = ? AND failed_at > ?",
           (user_email.lower(), since)).fetchone()[0]

    def record_login_failure(self, user_email):
        self.connection.execute("INSERT INTO login_failures VALUES (?, ?)", (user_email.lower(), time.time()))
        # keep the table small: forget anything older than a day
        self.connection.execute("DELETE FROM login_failures WHERE failed_at < ?", (time.time() - 86400,))
        self.connection.commit()

    def clear_login_failures(self, user_email):
        self.connection.execute("DELETE FROM login_failures WHERE user_email = ?", (user_email.lower(),))
        self.connection.commit()
