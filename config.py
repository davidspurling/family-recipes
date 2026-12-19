"""
Site settings.

Each setting is taken from the first place that has it:
   1. an environment variable (how Docker, Synology and hosting panels pass settings)
   2. settings.toml in the data folder (optional - see settings.example.toml)
   3. the defaults below

The site name, home page welcome line, recipe categories and tag colors
are kept in the database and changed from the admin menu. A new database
starts with the STARTING_ values below.

Everything the site stores lives in one data folder (default: ./data):
   recipe.db       the recipes, users, tags, categories and site settings
   logs/           the activity log (who added, edited or deleted what)
   secret_key      signs login cookies - created automatically, keep it private
   settings.toml   optional server settings (https)
   cookbook.pdf    the printable cookbook, when an admin builds it (kept next
                   to recipe.db, wherever that is)
   recipe_images/  pictures of the original recipes (also next to recipe.db)

Environment variables:
   RECIPE_DATA_DIR         the data folder
   RECIPE_SETTINGS         settings file      (default: <data>/settings.toml)
   RECIPE_DB               database file      (default: <data>/recipe.db)
   RECIPE_LOG_DIR          log folder         (default: <data>/logs)
   RECIPE_SECRET_KEY_FILE  secret key file    (default: <data>/secret_key)
   RECIPE_COOKBOOK         cookbook PDF       (default: cookbook.pdf next to the database)
   RECIPE_IMAGE_DIR        recipe pictures    (default: recipe_images next to the database)
   RECIPE_NUTRITION_DB     USDA food data     (default: <data>/fdc.sqlite; see recipe-nutrition)
   SECRET_KEY              the secret key itself, instead of a file
   RECIPE_HTTPS            1 when the site is served over HTTPS
"""
import logging
import os
import secrets
import tomllib

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

DATA_DIR = os.path.abspath(os.environ.get("RECIPE_DATA_DIR") or os.path.join(BASE_DIR, "data"))


# ---------------------------------------------------------------- a new database
# What a new site starts with - changed afterwards from the admin menu
STARTING_SITE_NAME = "Family Recipes"
STARTING_HOME_INTRO = "A collection of our family's recipes."
STARTING_CATEGORIES = [
   "Appetizers",
   "Beverages",
   "Breads And Rolls",
   "Breakfast",
   "Cookies And Candy",
   "Desserts",
   "Dips And Spreads",
   "Household Stuff",
   "Main Dishes",
   "Salads",
   "Side Dishes",
   "Soups",
   "Spice Mixes",
]


# Badge colors a tag can have (class -> name shown on the Tags page)
TAG_COLOR_CHOICES = {
   "badge-primary": "Blue",
   "badge-success": "Green",
   "badge-danger": "Red",
   "badge-warning": "Yellow",
   "badge-info": "Teal",
   "bg-purple-custom": "Purple",
   "badge-secondary": "Gray",
   "badge-dark": "Black",
}


# ---------------------------------------------------------------- settings file
# Server settings, from settings.toml (or the environment)
DEFAULTS = {
   # true when visitors reach the site over https:// - login cookies are then
   # never sent over plain http. Leave false for a home server without HTTPS.
   "https": False,
}

SETTINGS_FILE = os.environ.get("RECIPE_SETTINGS") or os.path.join(DATA_DIR, "settings.toml")

# Settings an environment variable can fix (the setup page then leaves them alone)
ENV_VARS = {"https": "RECIPE_HTTPS"}


def _read_file(path):
    """The settings written in the file (not the defaults), checked."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "rb") as f:
            from_file = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise RuntimeError(f"{path} isn't valid: {e}") from None

    unknown = set(from_file) - set(DEFAULTS)
    if unknown:
        raise RuntimeError(f"{path}: unknown setting(s) {', '.join(sorted(unknown))} "
                           f"- expected {', '.join(DEFAULTS)}")
    if "https" in from_file and not isinstance(from_file["https"], bool):
        raise RuntimeError(f"{path}: https must be true or false")
    return from_file


def _load_settings(path):
    settings = dict(DEFAULTS)
    settings.update(_read_file(path))
    return settings


def _mtime(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def _apply(settings):
    global HTTPS
    https_env = os.environ.get("RECIPE_HTTPS")
    if https_env is None:
        HTTPS = settings["https"]
    else:
        # an environment variable wins over the settings file
        HTTPS = https_env.strip().lower() in ("1", "true", "yes", "on")


_settings_mtime = _mtime(SETTINGS_FILE)
_apply(_load_settings(SETTINGS_FILE))


def reload_if_changed():
    """Pick up settings.toml if it changed since it was read (for example,
    saved by the setup page in another worker). True if anything was reloaded."""
    global _settings_mtime
    mtime = _mtime(SETTINGS_FILE)
    if mtime == _settings_mtime:
        return False
    _settings_mtime = mtime
    try:
        _apply(_load_settings(SETTINGS_FILE))
    except RuntimeError as e:
        # a typo while the site is running: keep the settings it had
        logging.getLogger(__name__).warning(f"Settings not reloaded - {e}")
        return False
    return True


def set_by_environment(name):
    """The environment variable fixing this setting, if there is one."""
    var = ENV_VARS.get(name)
    if var is None or os.environ.get(var) is None:
        return None
    return var


def save_settings(**changes):
    """Write these settings to settings.toml (keeping the others in it) and use them."""
    global _settings_mtime
    values = _load_settings(SETTINGS_FILE)
    values.update(changes)
    folder = os.path.dirname(os.path.abspath(SETTINGS_FILE))
    os.makedirs(folder, exist_ok=True)
    temp = SETTINGS_FILE + ".new"
    with open(temp, "w", encoding="utf-8", newline="\n") as f:
        f.write(_settings_text(values))
    os.replace(temp, SETTINGS_FILE)
    _settings_mtime = _mtime(SETTINGS_FILE)
    _apply(values)


def _settings_text(values):
    return f"""# Recipe site server settings - written by the setup page. You can edit this
# file; the site picks up changes by itself. See settings.example.toml for notes.
# (The site name, welcome line, recipe categories and tag colors are changed
# from the admin menu.)

# true if people reach the site with https:// - login cookies are then never
# sent over plain http
https = {"true" if values["https"] else "false"}
"""


# ---------------------------------------------------------------- storage
DB_PATH = os.environ.get("RECIPE_DB") or os.path.join(DATA_DIR, "recipe.db")

LOG_DIR = os.environ.get("RECIPE_LOG_DIR") or os.path.join(DATA_DIR, "logs")
ACTIVITY_LOG = os.path.join(LOG_DIR, "recipe_activity.log")

# The printable cookbook, built from the Admin menu. Next to the database by
# default: the site can always write there (SQLite needs to)
COOKBOOK_PDF = os.path.abspath(os.environ.get("RECIPE_COOKBOOK")
                               or os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "cookbook.pdf"))

# Pictures of the original recipes (a photo or scan of the handwritten card),
# also next to the database by default
RECIPE_IMAGE_DIR = os.path.abspath(os.environ.get("RECIPE_IMAGE_DIR")
                                   or os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "recipe_images"))

# USDA FoodData Central foods for the nutrition estimate, built by the
# recipe-nutrition package (recipe-nutrition-import). Optional: without it
# recipe pages have no nutrition button.
NUTRITION_DB = os.path.abspath(os.environ.get("RECIPE_NUTRITION_DB") or os.path.join(DATA_DIR, "fdc.sqlite"))


# ---------------------------------------------------------------- icons
# The site's icons (browser tab, phone home screen). The built-in ones are an
# open cookbook; RECIPE_ICON_DIR points at a folder with your own icons,
# which needs every one of these files.
ICON_FILES = ("favicon.ico", "icon.svg", "apple-touch-icon.png",
              "icon-192.png", "icon-512.png", "icon-maskable-512.png")


def check_icon_dir(path):
    missing = [name for name in ICON_FILES if not os.path.isfile(os.path.join(path, name))]
    if missing:
        raise RuntimeError(f"Icon folder {path} is missing {', '.join(missing)}")
    return path


ICON_DIR = check_icon_dir(os.path.abspath(os.environ.get("RECIPE_ICON_DIR")
                                          or os.path.join(BASE_DIR, "static", "images")))


# ---------------------------------------------------------------- secret key
# Signs login cookies: anyone who knows it could forge an admin login. It's
# created on first run and kept in the data folder (never in git or a deploy).
SECRET_KEY_FILE = os.environ.get("RECIPE_SECRET_KEY_FILE") or os.path.join(DATA_DIR, "secret_key")


def _load_secret_key(path):
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    if os.path.exists(path):
        with open(path) as f:
            key = f.read().strip()
        if key:
            return key
    key = secrets.token_hex(32)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # readable by its owner (and group, for hosts where the web server
        # runs as a different user in the same group) - never by others
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
        with os.fdopen(fd, "w") as f:
            f.write(key + "\n")
    except FileExistsError:
        if os.path.isfile(path):
            return _load_secret_key(path)    # another worker created it first
        raise RuntimeError(f"Can't create the secret key file {path}: "
                           "something else is in the way. Set SECRET_KEY or another location.") from None
    except OSError as e:
        raise RuntimeError(f"Can't create the secret key file {path}: {e}. "
                           "Make the data folder writable, or set SECRET_KEY.") from None
    return key


SECRET_KEY = _load_secret_key(SECRET_KEY_FILE)


# ---------------------------------------------------------------- fixed app settings
USER_ROLES = {
   "write": "Add recipes, edit their own",
   "admin": "Edit any recipe, manage tags and users",
}
MIN_PASSWORD_LENGTH = 8

# Logins last this many days, instead of ending when the browser closes
LOGIN_DAYS = 30

# After this many wrong passwords for one account, its logins pause for
# this many minutes
MAX_LOGIN_FAILURES = 5
LOGIN_PAUSE_MINUTES = 15

# Pictures of the original recipe: the most one save of the edit page can
# upload, all pictures together (a phone photo is usually 2-8 MB), how many a
# recipe can have (e.g. both sides of a card), and the longest side, in
# pixels, a picture is shrunk to when saved - plenty to read handwriting, a
# few hundred KB each
MAX_UPLOAD_MB = 40
MAX_IMAGES_PER_RECIPE = 4
IMAGE_LONG_EDGE = 2000

# What a new recipe starts as
NEW_RECIPE_TEMPLATE = os.path.join(BASE_DIR, "database", "new_recipe.json")
