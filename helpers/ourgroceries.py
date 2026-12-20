"""
OurGroceries (ourgroceries.com) shopping lists: sign in, read a person's
shopping lists, add items to one.

OurGroceries has no public API. This makes the same requests their web site
makes, as the unofficial `ourgroceries` Python package does
(github.com/ljmerza/py-our-groceries, MIT license). If they change their site
this can stop working: every failure raises OurGroceriesError with a message
that can be shown to the person.

Signing in gives back OurGroceries' sign-in cookie and the person's team id.
The site keeps those two (helpers/grocery_links.py), never the password.
"""
import logging
import re

logger = logging.getLogger(__name__)

BASE_URL = "https://www.ourgroceries.com"
SIGN_IN_URL = BASE_URL + "/sign-in"
LISTS_URL = BASE_URL + "/your-lists/"
AUTH_COOKIE = "ourgroceries-auth"
TEAM_ID = re.compile(r'g_teamId = "(.*?)";')

# Seconds to wait for OurGroceries: to connect, then for its answer
TIMEOUT = (5, 15)


class OurGroceriesError(Exception):
    """OurGroceries couldn't be reached or didn't answer as expected."""


class SignedOut(OurGroceriesError):
    """The saved sign-in no longer works: the person must link again."""


def sign_in(email, password):
    """Sign in to OurGroceries. Returns (auth, team_id) to keep for later
    calls. A wrong email or password raises OurGroceriesError.

    Their sign-in takes two pages, as in a browser: the email first, then a
    page asking for the password (or, for an email they don't know, offering
    to create an account)."""
    import requests     # only loaded when someone uses OurGroceries

    with requests.Session() as web:
        try:
            first = web.post(SIGN_IN_URL, data={"emailAddress": email, "action": "email-address"},
                             timeout=TIMEOUT)
            fields, action = _password_form(first.text)
            if action == "create-account":
                raise OurGroceriesError("OurGroceries has no account with that email")
            if action is None:
                raise OurGroceriesError("Couldn't find OurGroceries' password page (their site may have changed)")
            fields["password"] = password
            fields["action"] = action
            second = web.post(SIGN_IN_URL, data=fields, timeout=TIMEOUT)
            auth = web.cookies.get(AUTH_COOKIE)
            if not auth:
                _log_refusal(second, web.cookies)
                raise OurGroceriesError("OurGroceries didn't accept that email and password")
            page = web.get(LISTS_URL, timeout=TIMEOUT)
        except requests.RequestException as e:
            raise OurGroceriesError(f"Couldn't reach OurGroceries ({e.__class__.__name__})") from e

    found = TEAM_ID.search(page.text)
    if not found:
        raise OurGroceriesError("Signed in, but couldn't find your OurGroceries lists "
                                "(their site may have changed)")
    return auth, found.group(1)


def _log_refusal(response, cookies):
    """Note what OurGroceries answered to a refused sign-in, to see whether
    their site changed: never the password or any cookie's value."""
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", response.text, flags=re.IGNORECASE | re.DOTALL)
    text = " ".join(re.sub(r"<[^>]+>", " ", text).split())
    text = re.sub(r"\S+@\S+", "<email>", text)      # their page repeats the email address
    redirects = [r.status_code for r in getattr(response, "history", [])]
    logger.warning("OurGroceries sign-in refused: status %s, redirects %s, page %s, cookies %s, text: %.400s",
                   response.status_code, redirects, getattr(response, "url", ""), sorted(cookies.keys()), text)


FORM = re.compile(r"<form\b.*?</form>", re.IGNORECASE | re.DOTALL)
INPUT = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
BUTTON = re.compile(r"<button\b[^>]*>", re.IGNORECASE)
ATTRIBUTE = re.compile(r'(\w+)="([^"]*)"')


def _password_form(page):
    """From the sign-in's second page: (the form's other fields to send back,
    the value of its submit button's "action"). (None, None) when the page
    has no such form."""
    for form in FORM.findall(page):
        fields = {}
        has_password = False
        for tag in INPUT.findall(form):
            attributes = dict(ATTRIBUTE.findall(tag))
            name = attributes.get("name")
            if not name:
                continue
            if attributes.get("type") == "password":
                has_password = True
            else:
                fields[name] = attributes.get("value", "")
        action = None
        for tag in BUTTON.findall(form):
            attributes = dict(ATTRIBUTE.findall(tag))
            if attributes.get("name") == "action":
                action = attributes.get("value")
        if has_password and action:
            return fields, action
    return None, None


def shopping_lists(auth, team_id):
    """The person's shopping lists as [{"id": ..., "name": ...}], in
    OurGroceries' order."""
    reply = _command(auth, team_id, {"command": "getOverview"})
    lists = reply.get("shoppingLists")
    if not isinstance(lists, list):
        raise OurGroceriesError("OurGroceries sent back something unexpected (their site may have changed)")
    result = []
    for item in lists:
        if item.get("id") and item.get("name"):
            result.append({"id": item["id"], "name": item["name"]})
    return result


def add_items(auth, team_id, list_id, items, note=""):
    """Add these items (text, one per item) to the list. OurGroceries puts
    each in its usual aisle category. note is shown under each item."""
    payload = []
    for value in items:
        entry = {"value": value, "listId": list_id}
        if note:
            entry["note"] = note
        payload.append(entry)
    _command(auth, team_id, {"command": "insertItems", "items": payload})


def _command(auth, team_id, body):
    """Send one command to OurGroceries and return its JSON answer."""
    import requests

    body = dict(body, teamId=team_id)
    try:
        response = requests.post(LISTS_URL, json=body, cookies={AUTH_COOKIE: auth},
                                 allow_redirects=False, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise OurGroceriesError(f"Couldn't reach OurGroceries ({e.__class__.__name__})") from e

    # Signed out: a 401, or a redirect to their sign-in page
    if response.status_code == 401 or 300 <= response.status_code < 400:
        raise SignedOut("OurGroceries has signed this site out")
    if response.status_code != 200:
        raise OurGroceriesError(f"OurGroceries answered with error {response.status_code}")
    try:
        return response.json()
    except ValueError as e:      # not JSON
        raise OurGroceriesError("OurGroceries sent back something unexpected "
                                "(their site may have changed)") from e
