"""
Crawlers that ignore robots.txt get a short 403 instead of the page; people,
link previews and uptime monitors get the site as usual.
"""
import pytest

from helpers import bots
from conftest import CAKE

META = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 "
        "Safari/537.36 (compatible; meta-webindexer/1.1 (+https://developers.facebook.com/docs/sharing/webmasters/crawler))")
PETAL = ("Mozilla/5.0 (Linux; Android 7.0;) AppleWebKit/537.36 (HTML, like Gecko) Mobile Safari/537.36 "
         "(compatible; PetalBot;+https://webmaster.petalsearch.com/site/petalbot)")
GOOGLE = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
IPHONE_PREVIEW = "Mozilla/5.0 (compatible; facebookexternalhit/1.1; Facebot Twitterbot/1.0)"
UPTIME = "Uptime-Kuma/2.5.13"
EDGE = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 "
        "Safari/537.36 Edg/159.0.0.0")
IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
          "Version/27.2 Mobile/15E148 Safari/604.1")


@pytest.mark.parametrize("agent, bot", [
    (META, True),
    (PETAL, True),
    (GOOGLE, True),
    ("SomeSpider/1.0", True),
    ("ExampleCrawler", True),
    (IPHONE_PREVIEW, False),        # link previews when a recipe is shared
    (UPTIME, False),
    (EDGE, False),
    (IPHONE, False),
    ("", False),
    (None, False),
])
def test_is_bot(agent, bot):
    assert bots.is_bot(agent) is bot


def get(client, url, agent):
    return client.get(url, headers={"User-Agent": agent})


@pytest.mark.parametrize("url", ["/", f"/view_recipe?recipe_id={CAKE}&scale=2", "/list_recipes", "/login"])
def test_crawlers_are_turned_away(client, url):
    response = get(client, url, META)
    assert response.status_code == 403
    assert "robots.txt" in response.get_data(as_text=True)


def test_crawlers_may_read_robots_txt(client):
    response = get(client, "/robots.txt", PETAL)
    assert response.status_code == 200
    assert "Disallow: /" in response.get_data(as_text=True)


@pytest.mark.parametrize("agent", [EDGE, IPHONE, UPTIME, IPHONE_PREVIEW])
def test_people_and_previews_get_the_page(client, agent):
    response = get(client, f"/view_recipe?recipe_id={CAKE}", agent)
    assert response.status_code == 200
