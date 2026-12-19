"""
Crawlers that ignore robots.txt (which asks every crawler to stay away).

With one slow page they can keep real visitors waiting, so the site answers
them with a short "403 Forbidden" instead of building the page. They may
still read robots.txt.

A visitor counts as a crawler when its user agent contains one of
BOT_WORDS, unless it also contains one of PREVIEW_WORDS: the link previews
that Facebook, Messenger and iPhone Messages show when someone shares a
recipe link (iPhone's says "facebookexternalhit ... Facebot Twitterbot").
Uptime monitors such as Uptime-Kuma have none of the words.
"""

BOT_WORDS = ("bot", "crawler", "spider", "webindexer")
PREVIEW_WORDS = ("facebookexternalhit",)


def is_bot(user_agent):
    """True if the user agent names itself a crawler (link previews aside)."""
    text = str(user_agent or "").lower()
    for word in PREVIEW_WORDS:
        if word in text:
            return False
    for word in BOT_WORDS:
        if word in text:
            return True
    return False
