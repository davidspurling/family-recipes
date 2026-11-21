import ipaddress
import json
import re
import socket
import time
import unicodedata
import uuid
from datetime import datetime
from urllib.parse import urljoin, urlparse

import config
from helpers import recipe_lines

# ---------------------------------------------------------------- fetching safely
# The importer fetches pages the user names, from the server. It must never
# be used to reach the server's own network (a router, an admin page, the
# server itself), even through a redirect from a public page.
MAX_REDIRECTS = 5
MAX_PAGE_BYTES = 5 * 1024 * 1024        # recipe pages are well under this
MAX_SECONDS = 20                        # for the whole fetch, however slow the site
USER_AGENT = "Mozilla/5.0 (compatible; family-recipe-importer)"

# The libraries for fetching and reading pages (requests, scrape_schema_recipe)
# are loaded only when a recipe is imported, not when the site starts: they'd
# add about a third to the site's memory, and importing is rare.


class BlockedAddressError(Exception):
    """The address (or one it redirected to) isn't a public web page."""


def _host_addresses(host):
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def url_is_allowed(url):
    """Only normal public web pages - never addresses on the server's own
    network."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        addresses = _host_addresses(parts.hostname)
    except (OSError, UnicodeError):
        return False
    return bool(addresses) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses)


def fetch_page(url):
    """The page's HTML. Every address, including each redirect, is checked;
    the size and total time are limited."""
    import requests
    started = time.monotonic()
    for _ in range(MAX_REDIRECTS + 1):
        if not url_is_allowed(url):
            raise BlockedAddressError(url)
        response = requests.get(url, headers={"User-Agent": USER_AGENT}, allow_redirects=False,
                                stream=True, timeout=(5, 10))
        try:
            if response.is_redirect:
                url = urljoin(url, response.headers.get("Location", ""))
                continue
            response.raise_for_status()
            body = bytearray()
            for chunk in response.iter_content(64 * 1024):
                body.extend(chunk)
                if len(body) > MAX_PAGE_BYTES:
                    raise ValueError("page too large")
                if time.monotonic() - started > MAX_SECONDS:
                    raise TimeoutError("page took too long")
            encoding = response.encoding or "utf-8"
            return bytes(body).decode(encoding, errors="replace")
        finally:
            response.close()
    raise ValueError("too many redirects")


def clean_text(value):
    """Tidy text from a web page: any kind of space or line break becomes a
    single space, invisible characters are removed, and real characters such
    as fractions and accented letters are kept."""
    if value is None:
        return ""
    chars = []
    for ch in str(value):
        if ch.isspace():
            chars.append(" ")
        elif unicodedata.category(ch) in ("Cc", "Cf"):   # control / invisible
            continue
        else:
            chars.append(ch)
    return re.sub(r" +", " ", "".join(chars)).strip()


def instruction_steps(value):
    """Steps from schema.org recipeInstructions, which sites publish as one
    block of text, a list of strings, a list of HowToStep items, or
    HowToSection groups containing steps. A section's name ("For the sauce")
    becomes a section heading line before its steps."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        if "itemListElement" in value:            # HowToSection
            name = clean_text(value.get("name"))
            steps = [s for s in instruction_steps(value["itemListElement"]) if clean_text(s)]
            if name and steps:                      # an empty section gets no heading
                return [recipe_lines.make_heading(name)] + steps
            return steps
        return [value.get("text") or value.get("name") or ""]
    if isinstance(value, (list, tuple)):
        steps = []
        for item in value:
            steps.extend(instruction_steps(item))
        return steps
    return [str(value)]


def as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def scrape_url(url, author):
    """The recipe on that page, ready for the editor, or None if there isn't
    one. Raises BlockedAddressError for addresses that aren't public web pages."""
    import scrape_schema_recipe
    recipe_list = scrape_schema_recipe.loads(fetch_page(url), python_objects=True)
    if not recipe_list:
        return None
    scraped_recipe = recipe_list[0]

    # Start from an empty recipe
    with open(config.NEW_RECIPE_TEMPLATE, 'r') as file:
        recipe_json = json.load(file)

    # The time now, as stored in recipes
    now = datetime.now()
    formatted_timestamp = now.strftime("%Y-%m-%d %H:%M:%S")

    # Its id, when it was created and who imported it
    new_recipe_id = str(uuid.uuid4())
    recipe_json['uuid'] = new_recipe_id
    recipe_json['dateCreated'] = formatted_timestamp
    recipe_json['author'] = author

    # Name
    recipe_json['name'] = clean_text(scraped_recipe.get('name'))

    # Ingredients (older pages call them "ingredients")
    ingredients = scraped_recipe.get('recipeIngredient') or scraped_recipe.get('ingredients')
    ingredients = [clean_text(i) for i in as_list(ingredients)]
    recipe_json['recipeIngredient'] = [i for i in ingredients if i] or [""]

    # Instructions
    steps = [clean_text(s) for s in instruction_steps(scraped_recipe.get('recipeInstructions'))]
    recipe_json['recipeInstruction'] = [s for s in steps if s] or [""]

    return recipe_json
