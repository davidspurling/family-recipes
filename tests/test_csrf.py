"""
Security tokens: forms that change data are refused unless they carry
the secret token from the user's session (so another website can't
submit them on a logged-in user's behalf).
"""
import pytest

from conftest import ADMIN, ALICE, CAKE, CSRF, flashes, get_recipe, login_as

BAD_TOKENS = [None, "", "wrong-token"]


def with_token(data, token):
    # None means "no token at all" (the test client leaves the field out)
    return dict(data, csrf_token=token)


# ------------------------------------------------ recipe delete
@pytest.mark.parametrize("token", BAD_TOKENS)
def test_recipe_delete_refused_without_valid_token(client, db, token):
    login_as(client, ALICE)
    client.post("/delete_recipe", data=with_token({"recipe_id": CAKE}, token))
    assert get_recipe(db, CAKE) is not None
    assert "Form expired or invalid - please try again" in flashes(client)


def test_recipe_delete_works_with_valid_token(client, db):
    login_as(client, ALICE)
    client.post("/delete_recipe", data={"recipe_id": CAKE, "csrf_token": CSRF})
    assert get_recipe(db, CAKE) is None


def test_recipe_delete_link_no_longer_works(client, db):
    login_as(client, ALICE)
    response = client.get(f"/delete_recipe?recipe_id={CAKE}&author={ALICE}")
    assert response.status_code == 405  # GET not allowed
    assert get_recipe(db, CAKE) is not None


def test_token_must_match_this_users_session(client, db):
    # A token is only valid in the session it was issued to
    login_as(client, ALICE)
    with client.session_transaction() as s:
        s["csrf_token"] = "alices-real-token"
    client.post("/delete_recipe", data={"recipe_id": CAKE, "csrf_token": CSRF})
    assert get_recipe(db, CAKE) is not None


def test_no_token_in_session_means_refused(client, db):
    login_as(client, ALICE)
    with client.session_transaction() as s:
        del s["csrf_token"]
    client.post("/delete_recipe", data={"recipe_id": CAKE, "csrf_token": ""})
    assert get_recipe(db, CAKE) is not None


# ------------------------------------------------ tag create / delete
def tag_exists(db, name):
    return db.execute("SELECT 1 FROM tag_tbl WHERE tag_name = ?", (name,)).fetchone() is not None


@pytest.mark.parametrize("token", BAD_TOKENS)
def test_tag_create_refused_without_valid_token(client, db, token):
    login_as(client, ADMIN)
    client.post("/tags", data=with_token({"create_tag": "sneaky", "tag_color": "badge-success"}, token))
    assert not tag_exists(db, "sneaky")


@pytest.mark.parametrize("token", BAD_TOKENS)
def test_tag_delete_refused_without_valid_token(client, db, token):
    login_as(client, ADMIN)
    client.post("/tags", data=with_token({"delete_tag": "quick"}, token))
    assert tag_exists(db, "quick")


def test_old_tag_delete_link_does_nothing(client, db):
    login_as(client, ADMIN)
    client.get("/tags?delete_tag=quick")
    assert tag_exists(db, "quick")


def test_tag_create_and_delete_work_with_valid_token(client, db):
    login_as(client, ADMIN)
    client.post("/tags", data={"create_tag": "brunch", "tag_color": "badge-danger", "csrf_token": CSRF})
    assert tag_exists(db, "brunch")
    client.post("/tags", data={"delete_tag": "brunch", "csrf_token": CSRF})
    assert not tag_exists(db, "brunch")


def test_pages_include_the_token_in_their_forms(client):
    login_as(client, ADMIN)
    for url in ["/tags", f"/edit_recipe?recipe_id={CAKE}"]:
        assert f'name="csrf_token" value="{CSRF}"' in client.get(url).data.decode()
