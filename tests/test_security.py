"""
Security: password hashing (and upgrading old MD5 hashes), login limits,
login cookies, CSRF on every form, change-password checks, and the URL
importer refusing addresses on the server's own network.
"""
import pytest
import requests
from werkzeug.security import check_password_hash

import app as app_module
from helpers import import_recipe as import_module
from conftest import ADMIN, ALICE, BOB, CAKE, PASSWORD, flashes, get_recipe, login_as, md5


def stored_hash(db, email):
    return db.execute("SELECT user_password FROM users WHERE user_email = ?", (email,)).fetchone()[0]


def log_in(client, email, password, **extra):
    return client.post("/auth_user", data={"user_email": email, "password": password, **extra})


def logged_in_as(client):
    with client.session_transaction() as s:
        return s.get("user_email")


# ------------------------------------------------------------ password hashing
def test_old_md5_password_still_works_and_is_upgraded(client, db):
    assert stored_hash(db, ALICE) == md5(PASSWORD)          # seeded the old way
    log_in(client, ALICE, PASSWORD)
    assert logged_in_as(client) == ALICE
    new = stored_hash(db, ALICE)
    assert new.startswith("scrypt:") and check_password_hash(new, PASSWORD)

    client.get("/logout")
    log_in(client, ALICE, PASSWORD)                          # works with the new hash too
    assert logged_in_as(client) == ALICE


def test_wrong_password_does_not_upgrade_or_log_in(client, db):
    log_in(client, ALICE, "wrong")
    assert logged_in_as(client) is None
    assert stored_hash(db, ALICE) == md5(PASSWORD)


def test_old_md5_hashes_are_wrapped_at_startup(client, db, db_path):
    from helpers import db_setup
    db_setup.init_db(db_path)                                # as when the site starts
    wrapped = stored_hash(db, ALICE)
    assert wrapped.startswith("md5+scrypt:") and md5(PASSWORD) not in wrapped
    db_setup.init_db(db_path)
    assert stored_hash(db, ALICE) == wrapped                 # only once

    log_in(client, ALICE, "wrong")
    assert logged_in_as(client) is None and stored_hash(db, ALICE) == wrapped
    log_in(client, ALICE, PASSWORD)                          # the same password still works...
    assert logged_in_as(client) == ALICE
    assert stored_hash(db, ALICE).startswith("scrypt:")      # ...and gets an ordinary modern hash


def test_same_password_gets_different_hashes(client, db):
    login_as(client, ADMIN)
    for email in [ALICE, BOB]:
        client.post("/users", data={"action": "reset_password", "user_email": email,
                                        "password": "SamePass123"})
    assert stored_hash(db, ALICE) != stored_hash(db, BOB)    # salted


def test_odd_stored_hash_does_not_crash_login(client, db):
    db.execute("UPDATE users SET user_password = 'not-a-hash' WHERE user_email = ?", (ALICE,))
    db.commit()
    log_in(client, ALICE, PASSWORD)
    assert logged_in_as(client) is None


# ------------------------------------------------------------ login limits
def test_five_wrong_passwords_pause_that_account(client):
    for _ in range(5):
        log_in(client, ALICE, "wrong")
    flashes(client)
    log_in(client, ALICE, PASSWORD)                          # right password, but paused
    assert logged_in_as(client) is None
    assert "Too many failed attempts - try again in 15 minutes" in flashes(client)


def test_pause_only_affects_that_account(client):
    for _ in range(5):
        log_in(client, ALICE, "wrong")
    log_in(client, BOB, PASSWORD)
    assert logged_in_as(client) == BOB


def test_pause_also_matches_different_capitals(client):
    for _ in range(5):
        log_in(client, ALICE.upper(), "wrong")
    log_in(client, ALICE, PASSWORD)
    assert logged_in_as(client) is None


def test_pause_ends_after_15_minutes(client, monkeypatch):
    from helpers import user_db
    for _ in range(5):
        log_in(client, ALICE, "wrong")
    real_time = user_db.time.time
    monkeypatch.setattr(user_db.time, "time", lambda: real_time() + 16 * 60)
    log_in(client, ALICE, PASSWORD)
    assert logged_in_as(client) == ALICE


def test_successful_login_clears_earlier_failures(client):
    for _ in range(4):
        log_in(client, ALICE, "wrong")
    log_in(client, ALICE, PASSWORD)
    client.get("/logout")
    for _ in range(4):
        log_in(client, ALICE, "wrong")
    log_in(client, ALICE, PASSWORD)                          # only 4 since the success
    assert logged_in_as(client) == ALICE


# ------------------------------------------------------------ login session and cookie
def test_login_starts_a_fresh_session(client):
    with client.session_transaction() as s:
        s["left_over"] = "from before"
    log_in(client, ALICE, PASSWORD)
    with client.session_transaction() as s:
        assert "left_over" not in s
        assert s["user_email"] == ALICE


def test_login_email_ignores_capitals(client, db):
    log_in(client, " " + ALICE.upper() + " ", PASSWORD)
    assert logged_in_as(client) == ALICE                     # stored as it was saved
    assert stored_hash(db, ALICE).startswith("scrypt:")


def test_cookie_flags(client):
    cookie = log_in(client, ALICE, PASSWORD).headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert "Secure" not in cookie                            # tests run without HTTPS


def test_cookie_secure_when_site_uses_https(client, monkeypatch):
    monkeypatch.setitem(app_module.app.config, "SESSION_COOKIE_SECURE", True)
    cookie = log_in(client, ALICE, PASSWORD).headers["Set-Cookie"]
    assert "Secure" in cookie


# ------------------------------------------------------------ CSRF on every form
@pytest.mark.parametrize("url, data", [
    ("/save_recipe", {"uuid": CAKE, "category": "Desserts", "recipe_name": "Hacked",
                      "ingred[]": ["x"], "directions[]": ["y"]}),
    ("/update_tags", {"recipe_id": CAKE, "selectedTags[]": ["holiday"]}),
    ("/change_password", {"current_password": PASSWORD, "password": "Hacked1234"}),
    ("/import_recipe", {"recipe_url": "https://recipes.example.com/x"}),
])
@pytest.mark.parametrize("token", [None, "wrong"])
def test_forms_refused_without_token(client, db, url, data, token):
    login_as(client, ALICE)
    client.post(url, data=dict(data, csrf_token=token))
    assert "Form expired or invalid - please try again" in flashes(client)
    assert get_recipe(db, CAKE)["name"] == "Chocolate Cake"
    assert stored_hash(db, ALICE) == md5(PASSWORD)


def test_login_form_refused_without_token(client):
    response = log_in(client, ALICE, PASSWORD, csrf_token=None)
    assert response.location.endswith("/login")
    assert logged_in_as(client) is None


def test_search_refused_without_token_goes_home(client):
    response = client.post("/list_recipes", data={"search": "cake", "csrf_token": None})
    assert response.location.endswith("/")


def test_refused_form_returns_to_the_page_it_came_from(client):
    login_as(client, ALICE)
    response = client.post("/update_tags", data={"recipe_id": CAKE, "csrf_token": "wrong"},
                           headers={"Referer": f"http://localhost/view_recipe?recipe_id={CAKE}"})
    assert response.location.endswith(f"/view_recipe?recipe_id={CAKE}")


def test_refused_form_never_redirects_to_another_site(client):
    login_as(client, ALICE)
    response = client.post("/update_tags", data={"recipe_id": CAKE, "csrf_token": "wrong"},
                           headers={"Referer": "https://evil.example.com/page"})
    assert response.location == "/"


@pytest.mark.parametrize("page", ["/login", f"/view_recipe?recipe_id={CAKE}", "/"])
def test_pages_with_forms_include_the_token(client, page):
    login_as(client, ALICE)
    assert 'name="csrf_token"' in client.get(page).data.decode()


def test_edit_and_password_pages_include_the_token(client):
    login_as(client, ALICE)
    for page in [f"/edit_recipe?recipe_id={CAKE}", "/change_password", "/import_recipe"]:
        assert 'name="csrf_token"' in client.get(page).data.decode(), page


# ------------------------------------------------------------ change password checks
@pytest.mark.parametrize("data, message", [
    ({"current_password": "wrong", "password": "NewPass456", "confirm_password": "NewPass456"},
     "Current password is incorrect"),
    ({"current_password": PASSWORD, "password": "short", "confirm_password": "short"},
     "New password must be at least 8 characters"),
    ({"current_password": PASSWORD, "password": "NewPass456", "confirm_password": "Different1"},
     "New passwords don't match"),
])
def test_change_password_checks(client, db, data, message):
    login_as(client, ALICE)
    response = client.post("/change_password", data=data)
    assert response.location.endswith("/change_password")
    assert message in flashes(client)
    assert stored_hash(db, ALICE) == md5(PASSWORD)


# ------------------------------------------------------------ URL import: no local addresses
@pytest.mark.parametrize("url, addresses", [
    ("file:///etc/passwd", ["93.184.216.34"]),
    ("ftp://recipes.example.com/x", ["93.184.216.34"]),
    ("http://localhost:5000/", ["127.0.0.1"]),
    ("http://nas.local/admin", ["192.168.1.10"]),
    ("http://10.0.0.5/", ["10.0.0.5"]),
    ("http://[::1]/", ["::1"]),
    ("http://169.254.169.254/latest/meta-data/", ["169.254.169.254"]),
    ("http://sneaky.example.com/", ["93.184.216.34", "192.168.1.1"]),   # any private answer
    ("not a url", ["93.184.216.34"]),
])
def test_import_refuses_local_addresses(client, monkeypatch, url, addresses):
    monkeypatch.setattr(import_module, "_host_addresses", lambda host: addresses)
    called = []
    monkeypatch.setattr(app_module, "scrape_url", lambda *a: called.append(a))
    login_as(client, ALICE)
    response = client.post("/import_recipe", data={"recipe_url": url})
    assert response.status_code == 200
    assert not called
    assert "That address can&#39;t be imported" in response.data.decode()


def test_import_refuses_names_that_dont_resolve(client, monkeypatch):
    def fail(host):
        raise OSError("no such host")
    monkeypatch.setattr(import_module, "_host_addresses", fail)
    login_as(client, ALICE)
    assert "can&#39;t be imported" in client.post("/import_recipe",
                                                  data={"recipe_url": "https://nowhere.invalid/"}).data.decode()


def test_import_allows_public_addresses(client, monkeypatch):
    called = []
    monkeypatch.setattr(app_module, "scrape_url", lambda url, author: called.append(url))
    login_as(client, ALICE)
    client.post("/import_recipe", data={"recipe_url": "  https://recipes.example.com/pancakes  "})
    assert called == ["https://recipes.example.com/pancakes"]


# ------------------------------------------------------------ logins end when the password changes
def copied_login(client):
    """Another browser with a copy of this browser's login cookie."""
    other = app_module.app.test_client()
    other.set_cookie("session", client.get_cookie("session").value)
    return other


def test_changing_your_password_ends_other_logins(client, db):
    log_in(client, ALICE, PASSWORD)
    elsewhere = copied_login(client)
    client.post("/change_password", data={"current_password": PASSWORD, "password": "NewPassword123",
                                          "confirm_password": "NewPassword123"})
    response = elsewhere.get(f"/edit_recipe?recipe_id={CAKE}")
    assert response.status_code == 302 and response.location.endswith("/login")


def test_admin_password_reset_ends_that_users_logins(client, db):
    alice = app_module.app.test_client()
    log_in(alice, ALICE, PASSWORD)
    assert alice.get(f"/edit_recipe?recipe_id={CAKE}").status_code == 200
    log_in(client, ADMIN, PASSWORD)
    client.post("/users", data={"action": "reset_password", "user_email": ALICE, "password": "Another123456"})
    assert alice.get(f"/edit_recipe?recipe_id={CAKE}").status_code == 302
    assert client.get("/users").status_code == 200          # the admin stays logged in


def test_logins_from_before_stamps_carry_on(client):
    login_as(client, ALICE)                                     # a session with no stamp
    assert client.get(f"/edit_recipe?recipe_id={CAKE}").status_code == 200
    with client.session_transaction() as s:
        assert s.get("stamp")                                   # ...which now has one


# ------------------------------------------------------------ URL import: redirects are checked too
class FakeResponse:
    def __init__(self, status=200, location=None, body=b"<html>recipe</html>"):
        self.status_code, self.headers, self._body = status, {}, body
        self.is_redirect = location is not None
        if location:
            self.headers["Location"] = location
        self.encoding = "utf-8"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def iter_content(self, size):
        for i in range(0, len(self._body), size):
            yield self._body[i:i + size]

    def close(self):
        pass


def fake_web(monkeypatch, pages, dns):
    """pages: url -> FakeResponse; dns: host -> address."""
    fetched = []

    def get(url, **kwargs):
        assert kwargs.get("allow_redirects") is False      # we follow redirects ourselves
        fetched.append(url)
        return pages[url]
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(import_module, "_host_addresses", lambda host: [dns[host]])
    return fetched


def test_redirect_to_a_private_address_is_refused(client, monkeypatch):
    fetched = fake_web(monkeypatch,
                       {"https://public.example/r": FakeResponse(302, "http://router.lan/admin"),
                        "http://router.lan/admin": FakeResponse()},
                       {"public.example": "93.184.216.34", "router.lan": "192.168.1.1"})
    login_as(client, ALICE)
    page = client.post("/import_recipe", data={"recipe_url": "https://public.example/r"}).data.decode()
    assert fetched == ["https://public.example/r"]               # the private page was never fetched
    assert "That address can&#39;t be imported" in page


def test_redirects_between_public_pages_are_followed(monkeypatch):
    fetched = fake_web(monkeypatch,
                       {"http://a.example/x": FakeResponse(301, "/y"),
                        "http://a.example/y": FakeResponse(302, "https://b.example/z"),
                        "https://b.example/z": FakeResponse(body=b"<p>caf\xc3\xa9</p>")},
                       {"a.example": "93.184.216.34", "b.example": "93.184.216.35"})
    assert import_module.fetch_page("http://a.example/x") == "<p>caf\u00e9</p>"
    assert fetched == ["http://a.example/x", "http://a.example/y", "https://b.example/z"]


def test_endless_redirects_and_huge_pages_are_refused(monkeypatch):
    fake_web(monkeypatch, {"http://loop.example/": FakeResponse(302, "http://loop.example/")},
             {"loop.example": "93.184.216.34"})
    with pytest.raises(ValueError, match="redirects"):
        import_module.fetch_page("http://loop.example/")
    fake_web(monkeypatch, {"http://big.example/": FakeResponse(body=b"x" * (import_module.MAX_PAGE_BYTES + 1))},
             {"big.example": "93.184.216.34"})
    with pytest.raises(ValueError, match="too large"):
        import_module.fetch_page("http://big.example/")


# ------------------------------------------------------------ browser protection headers
def test_security_headers(client, monkeypatch):
    for url in ["/", "/login", "/robots.txt", f"/view_recipe?recipe_id={CAKE}"]:
        headers = client.get(url).headers
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "SAMEORIGIN"
        assert headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert "Strict-Transport-Security" not in headers       # plain http: no
    monkeypatch.setattr(app_module.config, "HTTPS", True)
    assert client.get("/").headers["Strict-Transport-Security"] == "max-age=31536000"
