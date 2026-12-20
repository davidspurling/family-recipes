"""
OurGroceries: linking an account, picking a list, and sending ticked
ingredients from a recipe. OurGroceries itself is never contacted: the page
tests replace helpers/ourgroceries.py's calls, and the helper tests replace
the web requests it makes.
"""
import pytest
import requests

from conftest import ALICE, BOB, CAKE, flashes, login_as
from helpers import grocery_links, ourgroceries, scaling

LISTS = [{"id": "list-1", "name": "Kroger"}, {"id": "list-2", "name": "Costco"}]


class FakeOurGroceries:
    """Stands in for helpers/ourgroceries.py and records what was sent."""
    def __init__(self, monkeypatch, error=None):
        self.added = []
        self.error = error
        monkeypatch.setattr(ourgroceries, "sign_in", self.sign_in)
        monkeypatch.setattr(ourgroceries, "shopping_lists", self.shopping_lists)
        monkeypatch.setattr(ourgroceries, "add_items", self.add_items)

    def sign_in(self, email, password):
        if password != "right":
            raise ourgroceries.OurGroceriesError("OurGroceries didn't accept that email and password")
        return "auth-cookie", "team-1"

    def shopping_lists(self, auth, team_id):
        if self.error:
            raise self.error
        return LISTS

    def add_items(self, auth, team_id, list_id, items, note=""):
        if self.error:
            raise self.error
        self.added.append((auth, team_id, list_id, items, note))


def link_alice(db, list_id="list-1", list_name="Kroger"):
    grocery_links.save_sign_in(db, ALICE, "alice@example.com", "auth-cookie", "team-1")
    if list_id:
        grocery_links.choose_list(db, ALICE, list_id, list_name)


# ---------------------------------------------------------------- the account page
def test_page_needs_login(client):
    response = client.get("/ourgroceries")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_link_keeps_the_sign_in_but_never_the_password(client, db, monkeypatch):
    FakeOurGroceries(monkeypatch)
    login_as(client, ALICE)
    client.post("/ourgroceries", data={"action": "link", "og_email": "alice@example.com", "og_password": "right"})
    row = db.execute("SELECT * FROM grocery_link_tbl").fetchone()
    assert "right" not in row
    link = grocery_links.get(db, ALICE)
    assert link["auth"] == "auth-cookie"
    assert link["team_id"] == "team-1"
    assert link["list_id"] is None


def test_wrong_password_links_nothing(client, db, monkeypatch):
    FakeOurGroceries(monkeypatch)
    login_as(client, ALICE)
    client.post("/ourgroceries", data={"action": "link", "og_email": "alice@example.com", "og_password": "wrong"})
    assert grocery_links.get(db, ALICE) is None
    assert "didn't accept" in flashes(client)[0]


def test_linked_page_lists_the_shopping_lists(client, db, monkeypatch):
    FakeOurGroceries(monkeypatch)
    link_alice(db, list_id=None)
    login_as(client, ALICE)
    page = client.get("/ourgroceries").get_data(as_text=True)
    assert "Kroger" in page and "Costco" in page


def test_choose_a_list_saves_its_name_from_ourgroceries(client, db, monkeypatch):
    FakeOurGroceries(monkeypatch)
    link_alice(db, list_id=None)
    login_as(client, ALICE)
    client.post("/ourgroceries", data={"action": "choose_list", "list_id": "list-2"})
    link = grocery_links.get(db, ALICE)
    assert (link["list_id"], link["list_name"]) == ("list-2", "Costco")


def test_choose_a_list_that_isnt_theirs(client, db, monkeypatch):
    FakeOurGroceries(monkeypatch)
    link_alice(db)
    login_as(client, ALICE)
    client.post("/ourgroceries", data={"action": "choose_list", "list_id": "someone-elses"})
    assert grocery_links.get(db, ALICE)["list_id"] == "list-1"


def test_signed_out_page_asks_to_sign_in_again(client, db, monkeypatch):
    FakeOurGroceries(monkeypatch, error=ourgroceries.SignedOut("signed out"))
    link_alice(db)
    login_as(client, ALICE)
    page = client.get("/ourgroceries").get_data(as_text=True)
    assert "signed this site out" in page
    assert 'name="og_password"' in page


def test_unlink(client, db, monkeypatch):
    FakeOurGroceries(monkeypatch)
    link_alice(db)
    login_as(client, ALICE)
    client.post("/ourgroceries", data={"action": "unlink"})
    assert grocery_links.get(db, ALICE) is None


def test_links_are_per_person(client, db, monkeypatch):
    FakeOurGroceries(monkeypatch)
    link_alice(db)
    login_as(client, BOB)
    client.post("/ourgroceries", data={"action": "unlink"})
    assert grocery_links.get(db, ALICE) is not None
    assert grocery_links.get(db, BOB) is None


# ---------------------------------------------------------------- the recipe page
def test_recipe_page_offers_the_button_when_a_list_is_chosen(client, db):
    link_alice(db)
    login_as(client, ALICE)
    page = client.get(f"/view_recipe?recipe_id={CAKE}").get_data(as_text=True)
    assert "Add ticked to Kroger" in page
    assert 'name="grocery_item" value="2 cups flour"' in page


def test_recipe_page_points_to_setup_when_not_linked(client):
    login_as(client, ALICE)
    page = client.get(f"/view_recipe?recipe_id={CAKE}").get_data(as_text=True)
    assert "Send ingredients to OurGroceries" in page
    assert "grocery_item" not in page


def test_recipe_page_has_no_grocery_parts_for_visitors(client):
    page = client.get(f"/view_recipe?recipe_id={CAKE}").get_data(as_text=True)
    assert "OurGroceries" not in page


def test_ticked_ingredients_go_to_the_chosen_list(client, db, monkeypatch):
    fake = FakeOurGroceries(monkeypatch)
    link_alice(db)
    login_as(client, ALICE)
    response = client.post("/ourgroceries/add", data={"recipe_id": CAKE,
                                                      "grocery_item": ["2 cups flour", "1 cup  cocoa powder"]})
    assert fake.added == [("auth-cookie", "team-1", "list-1", ["flour", "cocoa powder"], "For Chocolate Cake")]
    assert "#ingredients" in response.headers["Location"]
    assert flashes(client) == ["Added 2 items to Kroger"]


def test_only_names_go_each_once(client, db, monkeypatch):
    fake = FakeOurGroceries(monkeypatch)
    link_alice(db)
    login_as(client, ALICE)
    client.post("/ourgroceries/add", data={"recipe_id": CAKE, "grocery_item": [
        "1 (15 oz) can black beans, drained and rinsed", "2 Tbsp butter, softened", "1/4 cup Butter, melted"]})
    assert fake.added[0][3] == ["black beans", "butter"]


def test_whole_line_goes_without_the_parser(client, db, monkeypatch):
    fake = FakeOurGroceries(monkeypatch)
    monkeypatch.setattr(scaling, "available", lambda: False)
    link_alice(db)
    login_as(client, ALICE)
    client.post("/ourgroceries/add", data={"recipe_id": CAKE, "grocery_item": "2 cups flour"})
    assert fake.added[0][3] == ["2 cups flour"]


def test_nothing_ticked(client, db, monkeypatch):
    fake = FakeOurGroceries(monkeypatch)
    link_alice(db)
    login_as(client, ALICE)
    client.post("/ourgroceries/add", data={"recipe_id": CAKE})
    assert fake.added == []
    assert "Tick the ingredients" in flashes(client)[0]


def test_add_without_a_list_goes_to_setup(client, db, monkeypatch):
    fake = FakeOurGroceries(monkeypatch)
    link_alice(db, list_id=None)
    login_as(client, ALICE)
    response = client.post("/ourgroceries/add", data={"recipe_id": CAKE, "grocery_item": "2 cups flour"})
    assert fake.added == []
    assert response.headers["Location"].endswith("/ourgroceries")


def test_add_when_signed_out_goes_to_setup(client, db, monkeypatch):
    FakeOurGroceries(monkeypatch, error=ourgroceries.SignedOut("signed out"))
    link_alice(db)
    login_as(client, ALICE)
    response = client.post("/ourgroceries/add", data={"recipe_id": CAKE, "grocery_item": "2 cups flour"})
    assert response.headers["Location"].endswith("/ourgroceries")
    assert "link your account again" in flashes(client)[0]


def test_add_when_ourgroceries_is_down(client, db, monkeypatch):
    FakeOurGroceries(monkeypatch, error=ourgroceries.OurGroceriesError("Couldn't reach OurGroceries"))
    link_alice(db)
    login_as(client, ALICE)
    client.post("/ourgroceries/add", data={"recipe_id": CAKE, "grocery_item": "2 cups flour"})
    assert flashes(client) == ["Nothing was added: Couldn't reach OurGroceries"]


# ---------------------------------------------------------------- the helper
class FakeResponse:
    def __init__(self, status=200, body=None, text=""):
        self.status_code = status
        self.body = body
        self.text = text

    def json(self):
        if self.body is None:
            raise ValueError("not JSON")
        return self.body


# OurGroceries' second sign-in page (the shape of theirs, 2026-12)
PASSWORD_PAGE = """<form action="/sign-in" method="POST" class="labelTextFieldForm">
  <input name="emailAddress" type="text" style="display: none" value="alice@example.com">
  <input id="localeInput" name="locale" type="hidden">
  <input id="password" name="password" type="password" autofocus>
  <button type="submit" name="action" value="sign-in">Sign In</button>
</form>"""
NEW_ACCOUNT_PAGE = PASSWORD_PAGE.replace('value="sign-in"', 'value="create-account"')
TEAM_PAGE = 'var g_teamId = "team-42";\nvar other = "x";'


class FakeWebSession:
    """Stands in for requests.Session during sign_in: the email step answers
    with second_page; the password step sets the cookie (if any)."""
    def __init__(self, second_page, cookie="cookie-1", lists_page=TEAM_PAGE):
        self.cookies = {}
        self.second_page = second_page
        self.cookie = cookie
        self.lists_page = lists_page
        self.sent = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, data, timeout):
        self.sent.append(data)
        if data["action"] == "email-address":
            return FakeResponse(text=self.second_page)
        if self.cookie:
            self.cookies[ourgroceries.AUTH_COOKIE] = self.cookie
        return FakeResponse(text="")

    def get(self, url, timeout):
        return FakeResponse(text=self.lists_page)


def use_web(monkeypatch, web):
    monkeypatch.setattr(requests, "Session", lambda: web)
    return web


def test_sign_in_returns_the_cookie_and_team(monkeypatch):
    web = use_web(monkeypatch, FakeWebSession(PASSWORD_PAGE))
    assert ourgroceries.sign_in("alice@example.com", "pw") == ("cookie-1", "team-42")
    assert web.sent == [
        {"emailAddress": "alice@example.com", "action": "email-address"},
        {"emailAddress": "alice@example.com", "locale": "", "password": "pw", "action": "sign-in"}]


def test_sign_in_with_an_unknown_email_creates_nothing(monkeypatch):
    web = use_web(monkeypatch, FakeWebSession(NEW_ACCOUNT_PAGE))
    with pytest.raises(ourgroceries.OurGroceriesError, match="no account"):
        ourgroceries.sign_in("alice@example.com", "pw")
    assert len(web.sent) == 1


def test_sign_in_refused(monkeypatch):
    use_web(monkeypatch, FakeWebSession(PASSWORD_PAGE, cookie=None))
    with pytest.raises(ourgroceries.OurGroceriesError, match="didn't accept"):
        ourgroceries.sign_in("alice@example.com", "pw")


def test_sign_in_password_page_changed(monkeypatch):
    use_web(monkeypatch, FakeWebSession("<html>new look</html>"))
    with pytest.raises(ourgroceries.OurGroceriesError, match="password page"):
        ourgroceries.sign_in("alice@example.com", "pw")


def test_sign_in_lists_page_changed(monkeypatch):
    use_web(monkeypatch, FakeWebSession(PASSWORD_PAGE, lists_page="<html>new look</html>"))
    with pytest.raises(ourgroceries.OurGroceriesError, match="couldn't find"):
        ourgroceries.sign_in("alice@example.com", "pw")


def fake_post(monkeypatch, response):
    sent = []

    def post(url, json, cookies, allow_redirects, timeout):
        sent.append((json, cookies))
        return response
    monkeypatch.setattr(requests, "post", post)
    return sent


def test_shopping_lists(monkeypatch):
    reply = {"shoppingLists": [{"id": "a", "name": "Kroger", "activeCount": 3}, {"id": "b"}], "recipes": []}
    sent = fake_post(monkeypatch, FakeResponse(body=reply))
    assert ourgroceries.shopping_lists("cookie-1", "team-1") == [{"id": "a", "name": "Kroger"}]
    assert sent == [({"command": "getOverview", "teamId": "team-1"}, {ourgroceries.AUTH_COOKIE: "cookie-1"})]


def test_add_items_sends_one_entry_per_item(monkeypatch):
    sent = fake_post(monkeypatch, FakeResponse(body={}))
    ourgroceries.add_items("cookie-1", "team-1", "list-1", ["flour", "eggs"], "For Cake")
    assert sent[0][0] == {"command": "insertItems", "teamId": "team-1", "items": [
        {"value": "flour", "listId": "list-1", "note": "For Cake"},
        {"value": "eggs", "listId": "list-1", "note": "For Cake"}]}


@pytest.mark.parametrize("status", [401, 302])
def test_signed_out_answers(monkeypatch, status):
    fake_post(monkeypatch, FakeResponse(status=status))
    with pytest.raises(ourgroceries.SignedOut):
        ourgroceries.shopping_lists("cookie-1", "team-1")


def test_unexpected_answers(monkeypatch):
    fake_post(monkeypatch, FakeResponse(text="<html>"))
    with pytest.raises(ourgroceries.OurGroceriesError, match="unexpected"):
        ourgroceries.shopping_lists("cookie-1", "team-1")
    fake_post(monkeypatch, FakeResponse(status=500))
    with pytest.raises(ourgroceries.OurGroceriesError, match="500"):
        ourgroceries.shopping_lists("cookie-1", "team-1")


def test_cant_reach_ourgroceries(monkeypatch):
    def post(*args, **kwargs):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(ourgroceries.OurGroceriesError, match="Couldn't reach"):
        ourgroceries.shopping_lists("cookie-1", "team-1")
