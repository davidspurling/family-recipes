"""
Login, logout and password change, through the real forms.
"""
import pytest

from conftest import ADMIN, ALICE, PASSWORD, flashes


def log_in(client, email, password):
    return client.post("/auth_user", data={"user_email": email, "password": password})


def session_values(client):
    with client.session_transaction() as s:
        return dict(s)


@pytest.mark.parametrize("email, role", [(ALICE, "write"), (ADMIN, "admin")])
def test_correct_password_logs_in(client, email, role):
    response = log_in(client, email, PASSWORD)
    assert response.location.endswith("/")
    s = session_values(client)
    assert s["user_email"] == email
    assert s["user_role"] == role


@pytest.mark.parametrize("email, password", [
    (ALICE, "wrong"),
    (ALICE, ""),
    (ALICE, PASSWORD.lower()),           # passwords are case sensitive
    ("nobody@example.com", PASSWORD),     # unknown user
])
def test_failed_login(client, email, password):
    response = log_in(client, email, password)
    assert response.location.endswith("/login")
    assert "user_email" not in session_values(client)
    assert "Incorrect Username or Password" in flashes(client)


def test_logout_clears_the_session(client):
    log_in(client, ALICE, PASSWORD)
    client.get("/logout")
    assert "user_email" not in session_values(client)
    assert b"Logout" not in client.get("/").data


def test_change_password(client, capsys):
    log_in(client, ALICE, PASSWORD)
    response = client.post("/change_password", data={
        "current_password": PASSWORD, "password": "NewPass456", "confirm_password": "NewPass456"})
    assert response.location.endswith("/logout")

    # The new password must never be written to the server log
    assert "NewPass456" not in capsys.readouterr().out

    client.get("/logout")
    log_in(client, ALICE, PASSWORD)
    assert "user_email" not in session_values(client)      # old password gone
    log_in(client, ALICE, "NewPass456")
    assert session_values(client)["user_email"] == ALICE  # new one works


def test_change_password_only_changes_your_own(client):
    log_in(client, ALICE, PASSWORD)
    client.post("/change_password", data={"current_password": PASSWORD, "password": "NewPass456",
                                           "user_email": ADMIN})
    client.get("/logout")
    log_in(client, ADMIN, PASSWORD)
    assert session_values(client)["user_email"] == ADMIN
