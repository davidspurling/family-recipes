"""
User admin page: only admins; add users, edit name/role/active, reset
passwords; deactivated users can't log in and are logged out at once.
"""
import pytest

from werkzeug.security import check_password_hash

from conftest import ADMIN, ALICE, BOB, CSRF, PASSWORD, flashes, login_as, md5

NEW = "carol@example.com"


def user_row(db, email):
    return db.execute("SELECT user_name, user_role, user_password, user_active "
                      "FROM users WHERE user_email = ?", (email,)).fetchone()


def post(client, **data):
    data.setdefault("csrf_token", CSRF)
    return client.post("/users", data=data)


def create(client, email=NEW, name="Carol", role="write", password="Carrot1234"):
    return post(client, action="create", user_email=email, user_name=name,
                user_role=role, password=password)


def update(client, email, name, role, active=True):
    data = dict(action="update", user_email=email, user_name=name, user_role=role)
    if active:
        data["active"] = "on"
    return post(client, **data)


def log_in(client, email, password):
    return client.post("/auth_user", data={"user_email": email, "password": password})


# ------------------------------------------------------------ access
def test_logged_out_goes_to_login(client):
    assert client.get("/users").location.endswith("/login")
    assert create(client).location.endswith("/login")


def test_non_admin_is_refused(client, db):
    login_as(client, ALICE)
    assert client.get("/users").location.endswith("/")
    create(client)
    assert user_row(db, NEW) is None
    assert "Must be an admin to manage users" in flashes(client)


def test_admin_sees_all_users_and_menu_link(client):
    login_as(client, ADMIN)
    page = client.get("/users").data.decode()
    for email in [ADMIN, ALICE, BOB]:
        assert email in page
    assert ">Users</a>" in client.get("/").data.decode()


def test_menu_link_hidden_from_non_admins(client):
    login_as(client, ALICE)
    assert ">Users</a>" not in client.get("/").data.decode()


def test_missing_csrf_token_is_refused(client, db):
    login_as(client, ADMIN)
    post(client, csrf_token="wrong", action="create", user_email=NEW,
         user_name="Carol", user_role="write", password="Carrot1234")
    assert user_row(db, NEW) is None


# ------------------------------------------------------------ create
def test_create_user_who_can_then_log_in(client, db):
    login_as(client, ADMIN)
    create(client)
    name, role, password_hash, active = user_row(db, NEW)
    assert (name, role, active) == ("Carol", "write", "true")
    assert password_hash.startswith("scrypt:") and check_password_hash(password_hash, "Carrot1234")
    client.get("/logout")
    log_in(client, NEW, "Carrot1234")
    with client.session_transaction() as s:
        assert s["user_email"] == NEW


@pytest.mark.parametrize("email, name, role, password, message", [
    (ALICE, "Alice 2", "write", "Carrot1234", f"A user with email {ALICE} already exists"),
    (ALICE.upper(), "Alice 2", "write", "Carrot1234", f"A user with email {ALICE.upper()} already exists"),
    (NEW, "Carol", "write", "short", "Password must be at least 8 characters"),
    (NEW, "Carol", "superuser", "Carrot1234", "Choose a role"),
    ("not-an-email", "Carol", "write", "Carrot1234", "Enter an email address and a name"),
    (NEW, "  ", "write", "Carrot1234", "Enter an email address and a name"),
])
def test_create_rejects_bad_input(client, db, email, name, role, password, message):
    login_as(client, ADMIN)
    create(client, email, name, role, password)
    assert message in flashes(client)
    assert user_row(db, NEW) is None
    assert user_row(db, ALICE)[0] == "Alice"


# ------------------------------------------------------------ edit
def test_edit_name_and_role(client, db):
    login_as(client, ADMIN)
    update(client, BOB, "Robert", "admin")
    assert user_row(db, BOB)[:2] == ("Robert", "admin")


def test_role_change_applies_without_logging_out(client):
    login_as(client, ALICE)
    login_as(client, ADMIN)  # admin promotes alice in another browser
    update(client, ALICE, "Alice", "admin")
    login_as(client, ALICE)  # alice's cookie still says "write"
    client.get("/")
    with client.session_transaction() as s:
        assert s["user_role"] == "admin"


def test_admin_cannot_lock_themselves_out(client, db):
    login_as(client, ADMIN)
    update(client, ADMIN, "Admin Person", "write")
    update(client, ADMIN, "Admin Person", "admin", active=False)
    name, role, password, active = user_row(db, ADMIN)
    assert (role, active) == ("admin", "true")
    assert "You can't deactivate yourself or remove your own admin role" in flashes(client)


def test_edit_unknown_user(client):
    login_as(client, ADMIN)
    update(client, "nobody@example.com", "Nobody", "write")
    assert "User not found" in flashes(client)


# ------------------------------------------------------------ deactivate
def test_deactivated_user_cannot_log_in(client, db):
    login_as(client, ADMIN)
    update(client, BOB, "Bob", "write", active=False)
    assert user_row(db, BOB)[3] == "false"
    client.get("/logout")
    log_in(client, BOB, PASSWORD)
    with client.session_transaction() as s:
        assert "user_email" not in s
    assert "This account has been deactivated - ask an admin" in flashes(client)


def test_deactivated_user_is_logged_out_immediately(client):
    login_as(client, ADMIN)
    update(client, BOB, "Bob", "write", active=False)
    login_as(client, BOB)  # bob was already logged in
    response = client.get("/edit_recipe?recipe_id=recipe-soup")
    assert response.location.endswith("/")
    with client.session_transaction() as s:
        assert "user_email" not in s


def test_reactivated_user_can_log_in_again(client):
    login_as(client, ADMIN)
    update(client, BOB, "Bob", "write", active=False)
    update(client, BOB, "Bob", "write", active=True)
    client.get("/logout")
    log_in(client, BOB, PASSWORD)
    with client.session_transaction() as s:
        assert s["user_email"] == BOB


def test_deactivated_users_recipes_are_kept(client, db):
    login_as(client, ADMIN)
    update(client, BOB, "Bob", "write", active=False)
    assert db.execute("SELECT COUNT(*) FROM recipe_tbl WHERE recipe_id = 'recipe-soup'").fetchone()[0] == 1


# ------------------------------------------------------------ passwords
def test_reset_password(client, db):
    login_as(client, ADMIN)
    post(client, action="reset_password", user_email=ALICE, password="NewPass999")
    assert check_password_hash(user_row(db, ALICE)[2], "NewPass999")
    client.get("/logout")
    log_in(client, ALICE, "NewPass999")
    with client.session_transaction() as s:
        assert s["user_email"] == ALICE


def test_reset_password_too_short(client, db):
    login_as(client, ADMIN)
    post(client, action="reset_password", user_email=ALICE, password="abc")
    assert user_row(db, ALICE)[2] == md5(PASSWORD)


# ------------------------------------------------------------ activity log
def test_user_changes_are_logged_without_passwords(client, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    login_as(client, ADMIN)
    create(client)
    update(client, BOB, "Robert", "write", active=False)
    post(client, action="reset_password", user_email=ALICE, password="NewPass999")
    lines = [r.getMessage() for r in caplog.records if r.name == "recipe_activity"]
    assert lines == [
        f"ADDED    user {NEW} by {ADMIN} - Carol, write",
        f"EDITED   user {BOB} by {ADMIN} - name Bob -> Robert, active True -> False",
        f"PASSWORD user {ALICE} by {ADMIN} - reset by admin",
    ]
    assert not any("Carrot1234" in line or "NewPass999" in line for line in lines)


def test_edit_page_shows_user_and_locks_own_role(client):
    login_as(client, ADMIN)
    page = client.get(f"/users?user={BOB}").data.decode()
    assert "Edit Bob" in page and "Reset password" in page
    assert "You can't change your own role" not in page
    own = client.get(f"/users?user={ADMIN}").data.decode()
    assert "You can't change your own role" in own
