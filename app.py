import functools
import os
import config
import json
import uuid
import secrets
import tempfile
import logging
from urllib.parse import urlparse
from datetime import datetime, timedelta

from flask import (Flask, flash, g, jsonify, render_template, url_for, request, redirect, session, send_file,
                   send_from_directory)

from helpers import (bots, categories, cookbook, db_setup, export, grocery_links, ingredient_lines, line_check,
                     nutrition, ourgroceries, recipe_history, recipe_images, recipe_lines, request_db, scaling,
                     serving_size, servings, site_settings, tags)
from helpers.import_recipe import scrape_url, url_is_allowed, BlockedAddressError
from helpers.jinja_functions import get_user_name
from helpers.recipe_db import RecipeDB
from helpers.recipe_schema import recipe_schema
from helpers.user_db import UserDB, name_to_show

app = Flask(__name__)
app.secret_key = config.SECRET_KEY

# Errors the helpers log (e.g. a recipe line that couldn't be scaled) go
# where the server's own errors go: Gunicorn's error.log on the server.
# Run locally, Python prints them on the console instead.
_server_errors = logging.getLogger("gunicorn.error")
if _server_errors.handlers:
    logging.getLogger("helpers").handlers = _server_errors.handlers
    logging.getLogger("helpers").setLevel(logging.WARNING)

# Each page opens one database connection when it first needs it
# (request_db.connection()) and closes it here when the page is done
app.teardown_appcontext(request_db.close)

# Create the database, or any tables it's missing, when the site starts.
# Never removes or changes data, so it's safe on an existing database.
# If that fails (say, a folder the site can't write to), the site doesn't
# start at all: every page would fail anyway, and this says why.
try:
    db_setup.init_db(config.DB_PATH)
except Exception as e:
    raise RuntimeError(f"Couldn't set up the database at {config.DB_PATH}: {e}") from e

# Logins last a while instead of ending when the browser closes
app.permanent_session_lifetime = timedelta(days=config.LOGIN_DAYS)

# Let browsers keep CSS, scripts and images for a day instead of re-checking
# them on every page view
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = timedelta(days=1)

# The largest form the site takes - a picture of an original recipe is the
# only big one. Anything larger is refused before it's read (upload_too_big).
app.config['MAX_CONTENT_LENGTH'] = config.MAX_UPLOAD_MB * 1024 * 1024


@app.url_defaults
def static_file_version(endpoint, values):
    # A static file's address carries the time it last changed (?v=...), so
    # after a deploy browsers fetch the new CSS or script at once instead of
    # using the copy they kept for a day
    if endpoint != 'static' or 'filename' not in values:
        return
    path = os.path.join(app.static_folder, values['filename'])
    if os.path.isfile(path):
        values['v'] = int(os.path.getmtime(path))


# Login cookie: not readable by page scripts, not sent with requests started
# by other websites, and (when the site uses HTTPS) never sent unencrypted
app.config.update(
   SESSION_COOKIE_HTTPONLY=True,
   SESSION_COOKIE_SAMESITE="Lax",
)


# Server settings from settings.toml / environment (https)
def apply_settings():
    app.config['SESSION_COOKIE_SECURE'] = config.HTTPS


apply_settings()


@app.before_request
def turn_away_bots():
    # First, so a crawler costs no database or page work (see helpers/bots.py)
    if request.endpoint != 'robots_txt' and bots.is_bot(request.user_agent.string):
        return "Crawlers are not allowed here: see /robots.txt\n", 403, {"Content-Type": "text/plain"}


@app.before_request
def pick_up_changed_settings():
    # settings.toml was edited, or saved by the setup page in another worker
    if config.reload_if_changed():
        apply_settings()


# Site settings from the database (Site Settings page), read once per page
def current_site_settings():
    if 'site_settings' not in g:
        g.site_settings = site_settings.load(request_db.connection())
    return g.site_settings


def current_categories():
    if 'categories' not in g:
        g.categories = categories.names(request_db.connection())
    return g.categories


@app.context_processor
def site_settings_for_pages():
    s = current_site_settings()
    return {"title": s["site_name"], "home_intro": s["home_intro"],
            "categories": current_categories(), "listed_category": categories.matching}


app.jinja_env.globals['get_user_name'] = get_user_name
app.jinja_env.globals['is_heading'] = recipe_lines.is_heading      # recipe editor
app.jinja_env.globals['heading_text'] = recipe_lines.heading_text


@app.template_filter('when')
def when(moment):
    """A date and time for people: "Nov 16, 2026 at 3:42 pm"."""
    if isinstance(moment, str):
        moment = datetime.fromisoformat(moment)
    hour = moment.hour % 12
    if hour == 0:
        hour = 12
    if moment.hour < 12:
        am_pm = "am"
    else:
        am_pm = "pm"
    return f"{moment:%b} {moment.day}, {moment.year} at {hour}:{moment:%M} {am_pm}"


app.jinja_env.filters['file_size'] = cookbook.file_size


# CSRF protection: forms include a secret token kept in the user's session,
# so a form submitted from another website (which can't know it) is refused.
def csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(32)
    return session['csrf_token']


def csrf_valid():
    expected = session.get('csrf_token')
    submitted = request.form.get('csrf_token', '')
    return bool(expected) and secrets.compare_digest(submitted, expected)


app.jinja_env.globals['csrf_token'] = csrf_token


def same_site_referrer():
    """Where the form came from, if it was this site; otherwise the home page."""
    referrer = request.referrer or ""
    if referrer and urlparse(referrer).netloc == request.host:
        return referrer
    return url_for('index')


@app.before_request
def check_csrf():
    # Every form post must carry the token - checked here once for all forms
    if request.method == "POST" and not csrf_valid():
        if request.endpoint == 'count_view':     # sent in the background: nobody to tell
            return ('', 204)
        flash("Form expired or invalid - please try again", "danger")
        # Logged out (e.g. the login ran out)? Send them to log in again,
        # except for the search box, which anyone can use
        if not session.get('user_email') and request.endpoint != 'list_recipes':
            return redirect(url_for('login'))
        return redirect(same_site_referrer())


@app.errorhandler(413)
def upload_too_big(error):
    # A form bigger than MAX_CONTENT_LENGTH: in practice, huge picture files.
    # The edit page checks the size before sending, so this is rare.
    flash(f"The pictures were too big - up to {config.MAX_UPLOAD_MB} MB in all. Nothing was saved.", "danger")
    return redirect(same_site_referrer())


@app.after_request
def security_headers(response):
    # Browsers: don't guess file types; don't let other sites show these pages
    # inside theirs (tricking someone into clicking); only send the site's own
    # address to other sites, not the full page address
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    # On https: always use https for this site from now on (for a year)
    if config.HTTPS:
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
    return response


# First run: until the first admin account exists, every page goes to /setup
_has_users = set()      # databases known to have users (so we stop checking)


def site_needs_setup():
    if config.DB_PATH in _has_users:
        return False
    if db_setup.user_count(request_db.connection()) > 0:
        _has_users.add(config.DB_PATH)
        return False
    return True


# Files every visitor gets as they are, without the setup and login checks
PLAIN_FILES = ('static', 'robots_txt', 'web_manifest', 'site_icon', 'recipe_image')


@app.before_request
def first_run_setup():
    if request.endpoint == 'setup' or request.endpoint in PLAIN_FILES:
        return
    if site_needs_setup():
        return redirect(url_for('setup'))


# ---------------------------------------------------------------- who may see a page
def login_required(view):
    """The page is for logged-in users: anyone else is sent to log in."""
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get('user_email'):
            return redirect(url_for('login'))
        return view(*args, **kwargs)
    return wrapped


def admin_required(what):
    """The page is for admins; others are told they "must be an admin to <what>"."""
    def decorate(view):
        @functools.wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if session.get('user_role') != "admin":
                flash(f"Must be an admin to {what}", "danger")
                return redirect(url_for('index'))
            return view(*args, **kwargs)
        return wrapped
    return decorate


def start_session(user):
    """Log this user in: a fresh session, so nothing from before carries over."""
    session.clear()
    session.permanent = True
    session['user_email'] = user['email']
    session['user_role'] = user['role']
    session['stamp'] = user['stamp']


def tidy(text):
    """Text from a form box with runs of spaces (and line breaks) made single."""
    return ' '.join((text or '').split())


def site_text_problem(site_name, home_intro):
    if not site_name:
        return "Give your site a name"
    if len(site_name) > 60:
        return "Keep the site name to 60 characters or fewer"
    if len(home_intro) > 200:
        return "Keep the welcome line to 200 characters or fewer"
    return None


@app.route("/setup", methods=['GET', 'POST'])
def setup():
    if not site_needs_setup():
        return redirect(url_for('index'))

    # Visiting this page over https:// means the site uses it (directly, or
    # behind the host's proxy, which says so in X-Forwarded-Proto)
    using_https = request.is_secure or request.headers.get('X-Forwarded-Proto', '').lower() == 'https'

    def show(**form):
        return render_template('setup.html', page_title="Welcome", min_password=config.MIN_PASSWORD_LENGTH,
                               https_fixed_by=config.set_by_environment('https'),
                               using_https=using_https, **form)

    current = current_site_settings()
    if request.method == 'GET':
        return show(site_name=current['site_name'], home_intro_text=current['home_intro'])

    site_name = tidy(request.form.get('site_name'))
    home_intro = tidy(request.form.get('home_intro', current['home_intro']))
    user_name = (request.form.get('user_name') or '').strip()
    user_email = (request.form.get('user_email') or '').strip()
    password = request.form.get('password') or ''
    confirm = request.form.get('confirm_password')

    def again(message):
        flash(message, "danger")
        return show(site_name=site_name, home_intro_text=home_intro, user_name=user_name, user_email=user_email)

    problem = site_text_problem(site_name, home_intro)
    if problem:
        return again(problem)
    if not user_name or '@' not in user_email:
        return again("Enter your name and email address")
    if len(password) < config.MIN_PASSWORD_LENGTH:
        return again(f"Password must be at least {config.MIN_PASSWORD_LENGTH} characters")
    if confirm is not None and confirm != password:
        return again("Passwords don't match")

    user_db = UserDB(request_db.connection())
    # Check again: someone else may have finished setup a moment ago
    if (db_setup.user_count(request_db.connection()) > 0
          or not user_db.create_user(user_email, user_name, "admin", password)):
        flash("This site has already been set up - please log in", "danger")
        return redirect(url_for('login'))

    _has_users.add(config.DB_PATH)
    user_db = UserDB(request_db.connection())
    start_session(user_db.get_user(user_email))
    log_user_activity("ADDED", user_email, f"{user_name}, admin - first account (setup)")

    site_settings.save(request_db.connection(), site_name=site_name, home_intro=home_intro)
    if not config.set_by_environment('https'):
        try:
            config.save_settings(https=using_https)
            apply_settings()
        except OSError as e:
            flash(f"Couldn't save the https setting to {config.SETTINGS_FILE} ({e})", "warning")

    flash(f"Welcome, {user_name}! Your site is ready. Add family members from Admin > Users in the menu.", "success")
    return redirect(url_for('index'))


# Only a recipe's author or an admin may edit or delete it.
def can_edit(recipe_json):
    user_email = session.get('user_email')
    if not user_email or not recipe_json:
        return False
    return recipe_json.get('author') == user_email or session.get('user_role') == "admin"


app.jinja_env.globals['can_edit'] = can_edit


# Activity log: one line each time a recipe is added, edited or deleted, e.g.
#   2026-11-11 14:02:33  EDITED   "Chex Mix" (efddb4cb-...) by bob@example.com
class OneLinePerEntry(logging.Filter):
    """Line breaks in a recipe name, comment etc. become spaces, so text
    someone typed can't add fake lines to the log."""
    def filter(self, record):
        record.msg = " ".join(record.getMessage().splitlines())
        record.args = None
        return True


def setup_activity_log():
    logger = logging.getLogger("recipe_activity")
    logger.setLevel(logging.INFO)
    if not any(isinstance(f, OneLinePerEntry) for f in logger.filters):
        logger.addFilter(OneLinePerEntry())
    if not logger.handlers:
        try:
            os.makedirs(config.LOG_DIR, exist_ok=True)
            handler = logging.FileHandler(config.ACTIVITY_LOG, encoding="utf-8")
        except OSError as e:
            # Never stop the site over logging - fall back to the error log
            app.logger.warning(f"Can't open activity log {config.ACTIVITY_LOG}: {e}")
            handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%Y-%m-%d %H:%M:%S"))
        logger.addHandler(handler)
    return logger


activity_log = setup_activity_log()


def log_activity(action, recipe_json, extra=""):
    recipe_name = recipe_json.get('name') or "(no name)"
    message = f'{action:<8} "{recipe_name}" ({recipe_json.get("uuid")}) by {session.get("user_email")}'
    author = recipe_json.get('author')
    if action != "ADDED" and author and author != session.get('user_email'):
        message += f" (author {author})"
    if extra:
        message += f" - {extra}"
    activity_log.info(message)


def log_user_activity(action, user_email, extra=""):
    message = f'{action:<8} user {user_email} by {session.get("user_email")}'
    if extra:
        message += f" - {extra}"
    activity_log.info(message)


@app.before_request
def refresh_login():
    # Re-check the logged-in user on every page so a deactivated user is
    # logged out straight away and a role change applies without re-login.
    user_email = session.get('user_email')
    if not user_email or request.endpoint in PLAIN_FILES:
        return
    user_db = UserDB(request_db.connection())
    user = user_db.get_user(user_email)
    if user is None or not user['active']:
        session.clear()
        flash("Your account is no longer active", "danger")
        return redirect(url_for('index'))
    # The password was changed or reset since this login (e.g. by an admin
    # because someone else got hold of it): this login ends
    if session.get('stamp', user['stamp']) != user['stamp']:
        session.clear()
        flash("Your password was changed - please log in again", "warning")
        return redirect(url_for('login'))
    session['stamp'] = user['stamp']       # (logins from before stamps were kept)
    session['user_role'] = user['role']
    g.user_name = user['name']          # shown at the top of the account menu


@app.route("/robots.txt")
def robots_txt():
    # Tells well-behaved crawlers (search engines, AI scrapers) to stay away
    return send_from_directory(config.BASE_DIR, "robots.txt", mimetype="text/plain")


@app.route("/icons/<name>")
def site_icon(name):
    # The built-in icons, or the site's own (config.ICON_DIR)
    if name not in config.ICON_FILES:
        return "Not found", 404
    return send_from_directory(config.ICON_DIR, name)


@app.route("/site.webmanifest")
def web_manifest():
    # How the site looks when added to a phone's home screen, named after
    # the site name on the Site Settings page
    name = current_site_settings()["site_name"]
    icons = [
        {"src": url_for('site_icon', name='icon-192.png'), "sizes": "192x192", "type": "image/png"},
        {"src": url_for('site_icon', name='icon-512.png'), "sizes": "512x512", "type": "image/png"},
        {"src": url_for('site_icon', name='icon-maskable-512.png'), "sizes": "512x512",
         "type": "image/png", "purpose": "maskable"},
    ]
    manifest = {"name": name, "short_name": name, "start_url": "/", "display": "standalone",
                "background_color": "#000000", "theme_color": "#3b2a20", "icons": icons}
    return app.response_class(json.dumps(manifest, indent=2), mimetype="application/manifest+json")


# Printable cookbook: built from Admin > Printable Cookbook (config.COOKBOOK_PDF),
# or on a PC by windows/make_cookbook.bat and uploaded as static/cookbook.pdf.
# Whichever is newer is the one people get.
PC_COOKBOOK_PDF = os.path.join(config.BASE_DIR, "static", "cookbook.pdf")


def current_cookbook():
    """The cookbook PDF to serve, or None if there isn't one."""
    newest = None
    for path in (config.COOKBOOK_PDF, PC_COOKBOOK_PDF):
        if not os.path.isfile(path):
            continue
        if newest is None or os.path.getmtime(path) > os.path.getmtime(newest):
            newest = path
    return newest


def cookbook_available():
    return current_cookbook() is not None


app.jinja_env.globals['cookbook_available'] = cookbook_available


@app.route("/cookbook")
def cookbook_download():
    pdf = current_cookbook()
    if not pdf:
        flash("The cookbook isn't available yet", "danger")
        return redirect(url_for('index'))
    # saved under the book's own title, as set on the Printable Cookbook page
    title = current_site_settings()["cookbook_title"]
    return send_from_directory(os.path.dirname(pdf), os.path.basename(pdf),
                               mimetype="application/pdf", max_age=300,
                               download_name=f"{title}.pdf")


@app.route("/")
def index():

    # Get recent and most visited recipes.  Get all tags
    recipe_db = RecipeDB(request_db.connection())
    recent_list = recipe_db.get_recent_recipes()
    visited_list = recipe_db.get_most_viewed_recipes()
    tag_list = recipe_db.get_tags()

    # Show main page
    return render_template('index.html', data=recent_list, visited_list=visited_list, tag_list=tag_list)


@app.route("/list_recipes", methods=['POST', 'GET'])
def list_recipes():
    recipe_db = RecipeDB(request_db.connection())

    # A search from the search box
    if request.method == 'POST':
        search_term = request.form.get('search')
        result = recipe_db.search_recipes(search_term)
        page_title = f'Search: {search_term}'

    # A category or tag link
    else:
        category = request.args.get('category')
        tag_name = request.args.get('tag_name')

        if category:
            result = recipe_db.get_recipes_in_category(category)
            page_title = category
        else:
            result = recipe_db.get_recipes_by_tag(tag_name)
            page_title = f'Tag: {tag_name}' if tag_name else None

    # Show the matching recipes
    return render_template('list_recipes.html', data=result, page_title=page_title)


def editor_page(recipe, saved, page_title, **extra):
    """The recipe editor, with the recipe's pictures of the original."""
    images = []
    if saved:
        images = recipe_images.for_recipe(request_db.connection(), recipe['uuid'])
    return render_template('edit_recipe.html', recipe=recipe, saved=saved, page_title=page_title, images=images,
                           max_images=config.MAX_IMAGES_PER_RECIPE, max_upload_mb=config.MAX_UPLOAD_MB, **extra)


@app.route("/edit_recipe")
@login_required
def edit_recipe():
    # The time now, as stored in recipes
    now = datetime.now()
    formatted_timestamp = now.strftime("%Y-%m-%d %H:%M:%S")

    # Which recipe ("new" for a new one)
    recipe_id = request.args.get('recipe_id')

    if not recipe_id:
        flash("No recipe specified", "danger")
        return redirect(url_for('index'))

    # A new recipe starts from the empty template
    if recipe_id.upper() == "NEW":
        with open(config.NEW_RECIPE_TEMPLATE, 'r') as file:
            recipe_json = json.load(file)

        # Its id, when it was created and who wrote it
        new_recipe_id = str(uuid.uuid4())
        recipe_json['uuid'] = new_recipe_id
        recipe_json['dateCreated'] = formatted_timestamp
        recipe_json['author'] = session.get('user_email')

    # An existing recipe
    else:
        recipe_db = RecipeDB(request_db.connection())
        recipe_json = recipe_db.get_recipe_by_id(recipe_id)

    if recipe_json is None:
        flash("Recipe '" + recipe_id + "' Not Found", "danger")
        return redirect(url_for('index'))

    if not can_edit(recipe_json):
        flash("Must be author or admin to edit recipe", "danger")
        return redirect(url_for('view', recipe_id=recipe_id))

    # Show the editor
    return editor_page(recipe_json, saved=recipe_id.upper() != "NEW",
                       page_title="Edit " + (recipe_json.get('name') or "New Recipe"))


@app.route("/count_view", methods=['POST'])
def count_view():
    """A recipe page reports that it was viewed. Counting from the page's script,
    not when the page is sent, leaves out search engines and scrapers (which
    don't run scripts); the script also reports each recipe once per browser
    tab, so refreshes, Back and returning after a save don't count again."""
    recipe_id = request.form.get('recipe_id', '')
    recipe_db = RecipeDB(request_db.connection())
    if recipe_id and recipe_db.get_recipe_by_id(recipe_id) is not None:
        recipe_db.increment_recipe_view_count(recipe_id)
    return ('', 204)


@app.route("/cancel_recipe")
def cancel_recipe():
    """Cancel on a new or imported recipe that was never saved: say so, as
    the home page alone doesn't show what happened."""
    what = "Import" if request.args.get('imported') else "New recipe"
    flash(f"{what} canceled - the recipe wasn't saved", "info")
    return redirect(url_for('index'))


@app.route("/delete_recipe", methods=['POST'])
@login_required
def delete_recipe():
    recipe_id = request.form.get('recipe_id')

    # Look up the real author - never trust one sent by the browser
    recipe_db = RecipeDB(request_db.connection())
    recipe_json = recipe_db.get_recipe_by_id(recipe_id)

    if recipe_json is None:
        flash("Recipe not found", "danger")
        return redirect(url_for('index'))

    if can_edit(recipe_json):
        recipe_db.delete_recipe(recipe_id)
        log_activity("DELETED", recipe_json)
        flash("Deleted " + str(recipe_json.get('name')), "success")
        return redirect(url_for('index'))

    flash("Must be author or admin to delete recipe", "danger")
    return redirect(url_for('view', recipe_id=recipe_id))


@app.route("/save_recipe", methods=['POST'])
@login_required
def save_recipe():
    # The time now, as stored in recipes
    now = datetime.now()
    formatted_timestamp = now.strftime("%Y-%m-%d %H:%M:%S")

    # What was typed in the form
    recipe_id = request.form.get('uuid')
    category = request.form.getlist('category')
    recipe_name = request.form.get('recipe_name')
    recipe_yield, servings_problem = servings.from_form(request.form.get('servings'))
    # Section headings: the editor's heading button sends a flag per line
    ingredients = recipe_lines.from_form(request.form.getlist('ingred[]'),
                                         request.form.getlist('ingred_heading[]'))
    # One spelling for fractions, units and "to taste"
    ingredients = ingredient_lines.standardize_all(ingredients)
    instructions = recipe_lines.from_form(request.form.getlist('directions[]'),
                                          request.form.getlist('directions_heading[]'))

    if not recipe_id or not category:
        flash("Recipe could not be saved - missing id or category", "danger")
        return redirect(url_for('index'))

    def show_again(message):
        """The form again with everything typed, so nothing is lost."""
        flash(message, "danger")
        typed = {"uuid": recipe_id, "name": recipe_name, "recipeCategory": category[0],
                 "recipeYield": request.form.get('servings') or '',
                 "recipeIngredient": ingredients, "recipeInstruction": instructions,
                 "story": (request.form.get('story') or '').strip()[:4000]}
        recipe_db = RecipeDB(request_db.connection())
        saved = recipe_db.get_recipe_by_id(recipe_id) is not None
        return editor_page(typed, saved=saved, page_title="Edit " + (recipe_name or "Recipe"))

    if servings_problem:
        return show_again(servings_problem)

    # Only the site's own categories (the form only offers those), spelt as listed
    listed = categories.matching(category[0], current_categories())
    if listed is None:
        # e.g. an admin renamed it while this was being edited
        return show_again(f"\"{category[0]}\" isn't one of the site's categories any more - pick another")

    # The recipe as saved (None if it's new)
    recipe_db = RecipeDB(request_db.connection())
    recipe_json = recipe_db.get_recipe_by_id(recipe_id)
    is_new = recipe_json is None
    old_name = None if is_new else recipe_json.get('name')
    old_recipe = None if is_new else dict(recipe_json)

    # A deleted recipe's id can't be used again: a "new" recipe with it would
    # take over the old one's comments and history (and block restoring it)
    if is_new and recipe_db.get_recipe_history(recipe_id):
        return show_again("This recipe has been deleted, so it can't be saved - an admin can restore it "
                          "from Admin > Recently Deleted. Copy anything you typed that you want to keep.")

    if is_new:
        # New recipe: the person saving it is the author
        with open(config.NEW_RECIPE_TEMPLATE, 'r') as file:
            recipe_json = json.load(file)

        recipe_json['uuid'] = recipe_id
        recipe_json['dateCreated'] = formatted_timestamp
        recipe_json['author'] = session.get('user_email')

    elif not can_edit(recipe_json):
        # Existing recipe: only its author or an admin may change it.
        # The author is kept as stored - never taken from the form.
        flash("Must be author or admin to edit recipe", "danger")
        return redirect(url_for('view', recipe_id=recipe_id))

    # Pictures of the original to add and remove - checked before anything is
    # saved, so a bad picture leaves the recipe as it was
    try:
        new_pictures, remove_ids = picture_changes(recipe_id)
    except recipe_images.ImageProblem as e:
        return show_again(f"{e}. Nothing was saved - choose the picture again and press Save.")

    # Put the form's values into the recipe
    recipe_json['recipeCategory'] = listed
    recipe_json['name'] = recipe_name
    # Servings. Recipes from the template store "" when there are none, older
    # ones nothing: leave either alone unless a number was typed or removed,
    # so saving an unchanged recipe doesn't count as a change
    if recipe_yield or recipe_json.get('recipeYield'):
        recipe_json['recipeYield'] = recipe_yield
    recipe_json['recipeIngredient'] = ingredients
    recipe_json['recipeInstruction'] = instructions
    # Family story - only stored when filled in, so older recipes saved
    # without one don't count as changed
    story = (request.form.get('story') or '').strip()[:4000]
    if story:
        recipe_json['story'] = story
    else:
        recipe_json.pop('story', None)
    # Only the pictures changed (or nothing did): don't add an empty version
    # to the history
    text_changed = is_new or not recipe_history.same_content(recipe_json, old_recipe)

    if text_changed:
        recipe_json['dateModified'] = formatted_timestamp
        recipe_json['modifiedBy'] = session.get('user_email')
        recipe_db.upsert_recipe(recipe_id, json.dumps(recipe_json))

        if is_new:
            log_activity("ADDED", recipe_json)
        elif old_name != recipe_name:
            log_activity("EDITED", recipe_json, f'renamed from "{old_name}"')
        else:
            log_activity("EDITED", recipe_json)

        # A note about new or changed lines the parser may misread
        old_lines = set()
        if old_recipe:
            old_lines = set(str(line).strip() for line in old_recipe.get('recipeIngredient') or [])
        new_lines = [line for line in ingredients if str(line).strip() not in old_lines]
        note = line_check_note(line_check.problems(new_lines))
        if note:
            flash(note, "warning")

    # The pictures, once the recipe they belong to is saved
    con = request_db.connection()
    for image_id in remove_ids:
        recipe_images.remove(con, config.RECIPE_IMAGE_DIR, image_id)
    for jpeg in new_pictures:
        recipe_images.add(con, config.RECIPE_IMAGE_DIR, recipe_id, session['user_email'], jpeg)
    if remove_ids:
        log_activity("PICTURE", recipe_json, f"removed {len(remove_ids)}")
    if new_pictures:
        log_activity("PICTURE", recipe_json, f"added {len(new_pictures)}")

    # Return to recipe view page
    return redirect(url_for('view', recipe_id=recipe_id))


# At most this many lines in the note after saving
LINE_NOTE_MAX = 5


def line_check_note(problems):
    """The note after saving for lines scaling and nutrition may misread,
    or None when there are none."""
    if not problems:
        return None
    shown = [f'"{line}": {problem}' for line, problem in problems[:LINE_NOTE_MAX]]
    more = ""
    if len(problems) > LINE_NOTE_MAX:
        more = f" (and {len(problems) - LINE_NOTE_MAX} more)"
    return ("Saved. These ingredient lines may not scale or count right - edit the recipe to fix them, "
            "or leave them if they're fine: " + "; ".join(shown) + more)


def picture_changes(recipe_id):
    """What the edit form does to the recipe's pictures of the original:
    (the new pictures as JPEG bytes, ids of pictures to remove). Raises
    ImageProblem if a new one can't be used or there would be too many."""
    con = request_db.connection()
    current_ids = [image['id'] for image in recipe_images.for_recipe(con, recipe_id)]

    # Only this recipe's own pictures can be removed from its form
    remove_ids = []
    for value in request.form.getlist('remove_image'):
        try:
            image_id = int(value)
        except ValueError:
            continue
        if image_id in current_ids and image_id not in remove_ids:
            remove_ids.append(image_id)

    uploads = []
    for upload in request.files.getlist('image'):
        if upload.filename:              # the browser sends an empty one when none was chosen
            uploads.append(upload)
    if len(current_ids) - len(remove_ids) + len(uploads) > config.MAX_IMAGES_PER_RECIPE:
        raise recipe_images.ImageProblem(f"A recipe can have up to {config.MAX_IMAGES_PER_RECIPE} pictures")

    new_pictures = []
    for upload in uploads:
        try:
            new_pictures.append(recipe_images.prepare(upload.stream, config.IMAGE_LONG_EDGE))
        except recipe_images.ImageProblem as e:
            raise recipe_images.ImageProblem(f"{upload.filename}: {e}") from None
    return new_pictures, remove_ids


@app.route("/view_recipe")
def view():
    # Which recipe
    recipe_id = request.args.get('recipe_id')

    # The recipe, its tags and (for the family) comments
    recipe_db = RecipeDB(request_db.connection())
    recipe_json = recipe_db.get_recipe_by_id(recipe_id)

    if recipe_json is None:
        flash("Recipe not found", "danger")
        return redirect(url_for('index'))

    used_tags = recipe_db.get_recipe_tags(recipe_id)
    aval_tags = recipe_db.get_available_tags(recipe_id)

    # Only offer History when there's an earlier version to look at
    # (saves that changed nothing don't count, as on the History page)
    has_history = False
    comments = []
    if session.get('user_email'):
        versions = recipe_history.build_versions(recipe_db.get_recipe_history(recipe_id), recipe_json)
        has_history = len(versions) > 1
        # Comments are for the family: only shown to people who are logged in
        comments = recipe_db.get_comments(recipe_id)
        for c in comments:
            c['can_edit'] = c['email'].lower() == session['user_email'].lower()
            c['can_delete'] = c['can_edit'] or session.get('user_role') == "admin"

    # Their OurGroceries link (if any), for the "add ticked ingredients" button
    grocery_link = None
    if session.get('user_email'):
        grocery_link = grocery_links.get(request_db.connection(), session['user_email'])

    # The view isn't counted here: the page's script reports it (see count_view)

    # Who it's from: a family member's name (never their email address)
    author = recipe_json.get('author') or ''
    kitchen = name_to_show(author, get_user_name(author))

    ingredients = recipe_lines.items(recipe_json.get('recipeIngredient'))
    directions = recipe_lines.items(recipe_json.get('recipeInstruction'))

    # Scale buttons (only if recipe-scaler is installed and they're on in
    # Site Settings). Exact or Smart is remembered for the next recipe; the
    # scale itself is not. With Smart turned off in Site Settings, scaling is
    # always Exact and there's no choice.
    settings = current_site_settings()
    can_scale = settings['scaling_on'] and scaling.available()
    can_choose_smart = can_scale and settings['smart_scaling_on']
    scale = "1"
    if can_scale:
        scale = scaling.factor_from(request.args.get('scale'))
    scale_mode = scaling.EXACT
    if can_choose_smart:
        scale_mode = scaling.mode_from(request.args.get('mode'), session.get('scale_mode'))
        if request.args.get('mode') in scaling.MODES:
            session['scale_mode'] = scale_mode
    scale_notes = []
    if scale != "1":
        ingredients = scaling.scale_items(ingredients, scale, scale_mode)
        scale_notes = scaling.notes_box(ingredients, scaling.recipe_notes(scale, scaling.is_baked(directions)))

    # Show the recipe
    return render_template('view_recipe.html', page_title=recipe_json.get('name'), data=recipe_json,
                           recipe_id=recipe_id, kitchen=kitchen,
                           schema=recipe_schema(recipe_json, url_for('view', recipe_id=recipe_id, _external=True),
                                                kitchen),
                           ingredients=ingredients, directions=directions,
                           can_scale=can_scale, can_choose_smart=can_choose_smart, scale=scale,
                           scale_mode=scale_mode, scale_notes=scale_notes, scale_factors=scaling.FACTORS,
                           show_nutrition=nutrition_shown(recipe_json),
                           used_tags=used_tags, aval_tags=aval_tags, has_history=has_history,
                           comments=comments, grocery_link=grocery_link,
                           images=recipe_images.for_recipe(request_db.connection(), recipe_id))


# ---------------------------------------------------------------- comments
MAX_COMMENT_LENGTH = 2000


def comment_back(recipe_id):
    return redirect(url_for('view', recipe_id=recipe_id) + "#comments")


@app.route("/add_comment", methods=['POST'])
@login_required
def add_comment():
    recipe_id = request.form.get('recipe_id', '')
    text = (request.form.get('comment') or '').strip()

    recipe_db = RecipeDB(request_db.connection())
    recipe_json = recipe_db.get_recipe_by_id(recipe_id)
    if recipe_json is None:
        flash("Recipe not found", "danger")
        return redirect(url_for('index'))
    if not text:
        flash("Write something before adding a comment", "danger")
        return comment_back(recipe_id)
    recipe_db.add_comment(recipe_id, session['user_email'], text[:MAX_COMMENT_LENGTH])

    log_activity("COMMENT", recipe_json)
    return comment_back(recipe_id)


def _comment_for_change(recipe_db, allow_admin):
    """The comment named in the form, if this user may change it; else None."""
    try:
        comment = recipe_db.get_comment(int(request.form.get('comment_id', '')))
    except ValueError:
        return None
    if comment is None:
        return None
    own = comment['email'].lower() == session['user_email'].lower()
    if own or (allow_admin and session.get('user_role') == "admin"):
        return comment
    return None


@app.route("/edit_comment", methods=['POST'])
@login_required
def edit_comment():
    text = (request.form.get('comment') or '').strip()
    recipe_db = RecipeDB(request_db.connection())
    comment = _comment_for_change(recipe_db, allow_admin=False)   # only your own
    if comment is None:
        flash("You can only edit your own comments", "danger")
        return redirect(same_site_referrer())
    if not text:
        flash("A comment can't be empty - delete it instead", "danger")
        return comment_back(comment['recipe_id'])
    recipe_db.update_comment(comment['id'], text[:MAX_COMMENT_LENGTH])
    return comment_back(comment['recipe_id'])


@app.route("/delete_comment", methods=['POST'])
@login_required
def delete_comment():
    recipe_db = RecipeDB(request_db.connection())
    comment = _comment_for_change(recipe_db, allow_admin=True)    # yours, or any if admin
    if comment is None:
        flash("You can only delete your own comments", "danger")
        return redirect(same_site_referrer())
    recipe_db.delete_comment(comment['id'])
    recipe_json = recipe_db.get_recipe_by_id(comment['recipe_id']) or {"uuid": comment['recipe_id']}

    extra = "" if comment['email'].lower() == session['user_email'].lower() else f"written by {comment['email']}"
    log_activity("UNCOMMENT", recipe_json, extra)
    flash("Comment deleted", "success")
    return comment_back(comment['recipe_id'])


# ---------------------------------------------------------------- original recipe pictures
# A photo or scan of the original card or cookbook page (helpers/recipe_images.py).
# Everyone sees them, like the recipe. They're added and removed on the edit
# page, saved with the recipe (save_recipe and picture_changes).
@app.route("/recipe_image/<int:image_id>")
def recipe_image(image_id):
    # Only pictures of recipes that are on the site (not deleted ones)
    con = request_db.connection()
    image = recipe_images.get(con, image_id)
    if image is None or RecipeDB(con).get_recipe_by_id(image['recipe_id']) is None:
        return "Not found", 404
    # A picture never changes (a new one gets a new address), so browsers keep it
    return send_from_directory(config.RECIPE_IMAGE_DIR, image['file_name'], mimetype="image/jpeg",
                               max_age=int(timedelta(days=30).total_seconds()))


# ---------------------------------------------------------------- recently deleted
@app.route("/deleted_recipes")
@admin_required("see deleted recipes")
def deleted_recipes_page():
    recipe_db = RecipeDB(request_db.connection())
    deleted = recipe_db.get_deleted_recipes()
    comments = recipe_db.comment_counts([rid for rid, _, _ in deleted])

    recipes = []
    for recipe_id, recipe, deleted_at in deleted:
        author = recipe.get('author') or ''
        recipes.append({
           "id": recipe_id,
           "name": (recipe.get('name') or '').strip() or "(no name)",
           "category": recipe.get('recipeCategory') or '',
           "author": get_user_name(author) or author,
           "deleted_at": (deleted_at or '')[:16],
           "comments": comments.get(recipe_id, 0),
           "ingredients": recipe_lines.items(recipe.get('recipeIngredient')),
           "directions": recipe_lines.items(recipe.get('recipeInstruction')),
        })
    return render_template('deleted_recipes.html', recipes=recipes, page_title="Recently Deleted")


@app.route("/restore_recipe", methods=['POST'])
@admin_required("see deleted recipes")
def restore_recipe():
    recipe_id = request.form.get('recipe_id', '')
    recipe_db = RecipeDB(request_db.connection())
    deleted = recipe_db.get_deleted_recipe(recipe_id)
    restored = recipe_db.restore_recipe(recipe_id)

    if not restored:
        flash("That recipe isn't in the deleted list", "danger")
        return redirect(url_for('deleted_recipes_page'))

    recipe_json = deleted[0]
    recipe_json.setdefault('uuid', recipe_id)
    log_activity("RESTORED", recipe_json)
    flash(f"Restored {recipe_json.get('name') or 'the recipe'} - add its tags again if it had any", "success")
    return redirect(url_for('view', recipe_id=recipe_id))


# ---------------------------------------------------------------- recipe card
_card_icons = {}


def card_corner_icon():
    """The site's icon (config.ICON_DIR) for the corner of a recipe card: no
    black background, and its white parts drawn in the card's ink color
    (currentColor: recipe_card.html sets it) so they show on the paper.
    Read once per icon folder."""
    path = os.path.join(config.ICON_DIR, "icon.svg")
    if path not in _card_icons:
        import re
        from markupsafe import Markup
        with open(path, encoding="utf-8") as f:
            svg = f.read()
        svg = re.sub(r"<!--.*?-->", "", svg, flags=re.S)
        svg = re.sub(r'<rect [^>]*fill="#000"[^>]*/>', "", svg)
        svg = svg.replace('fill="#fff"', 'fill="currentColor"')
        svg = svg.replace('id="flame"', 'id="card-flame"').replace("url(#flame)", "url(#card-flame)")
        svg = svg.replace("<svg ", '<svg class="corner" aria-hidden="true" ', 1)
        _card_icons[path] = Markup(svg)
    return _card_icons[path]


@app.route("/recipe_card")
def recipe_card():
    recipe_id = request.args.get('recipe_id', '')
    recipe_db = RecipeDB(request_db.connection())
    recipe_json = recipe_db.get_recipe_by_id(recipe_id)

    if recipe_json is None:
        flash("Recipe not found", "danger")
        return redirect(url_for('index'))

    # "From the kitchen of ..." starts as the recipe's author
    author = recipe_json.get('author') or ''
    kitchen = name_to_show(author, get_user_name(author))

    return render_template('recipe_card.html', recipe=recipe_json, kitchen=kitchen,
                           ingredients=recipe_lines.items(recipe_json.get('recipeIngredient')),
                           directions=recipe_lines.items(recipe_json.get('recipeInstruction')),
                           corner_icon=card_corner_icon())


# ---------------------------------------------------------------- nutrition
def nutrition_shown(recipe):
    """True if this recipe gets the nutrition button and page."""
    if not current_site_settings()['nutrition_on']:
        return False
    return nutrition.available() and nutrition.for_recipe(recipe)


# The nutrition estimate: opened in its own tab from the recipe page
@app.route("/nutrition")
def nutrition_page():
    recipe_id = request.args.get('recipe_id', '')
    recipe_json = RecipeDB(request_db.connection()).get_recipe_by_id(recipe_id)
    if recipe_json is None:
        flash("Recipe not found", "danger")
        return redirect(url_for('index'))
    if not nutrition_shown(recipe_json):
        flash("This recipe has no nutrition estimate", "info")
        return redirect(url_for('view', recipe_id=recipe_id))

    result = nutrition.estimate(recipe_json, request_db.connection())
    can_fix = bool(session.get('user_email'))
    labels = {}
    if can_fix:
        labels = nutrition.labels(request_db.connection())
    return render_template('nutrition.html', page_title=f"Nutrition: {recipe_json.get('name')}",
                           recipe=recipe_json, result=result, shown=nutrition.SHOWN, sub_keys=nutrition.SUB_KEYS,
                           label_fields=nutrition.LABEL_FIELDS, labels=labels,
                           stored_servings=servings.number(recipe_json.get('recipeYield')),
                           servings_as_text=servings.as_text,
                           weight=serving_size.whole_recipe(recipe_json, result),
                           size_text=serving_size.size_text,
                           can_fix=can_fix)


# The Change box's food search (JSON for the page's script)
@app.route("/nutrition/search")
@login_required
def nutrition_search():
    return jsonify(nutrition.search(request.args.get('q')))


def nutrition_fixed(recipe_id, message):
    """Back to the recipe's nutrition page, at the line table."""
    if message:
        flash(message, "danger")
    return redirect(url_for('nutrition_page', recipe_id=recipe_id, _anchor='lines'))


# A fix for every recipe: the food an ingredient name stands for
@app.route("/nutrition/fix_food", methods=['POST'])
@login_required
def nutrition_fix_food():
    recipe_id = request.form.get('recipe_id', '')
    name = (request.form.get('name') or '').strip(" .").lower()
    fdc_id = request.form.get('fdc_id')
    try:
        description = nutrition.save_food(request_db.connection(), name, fdc_id, session.get('user_email'))
    except nutrition.FixError as e:
        return nutrition_fixed(recipe_id, str(e))
    activity_log.info(f'{"NUTRITION":<8} by {session.get("user_email")} - "{name}" -> {description} ({fdc_id})')
    flash(f'Every recipe now counts "{name}" as {description}', "success")
    return nutrition_fixed(recipe_id, None)


# A fix for every recipe: grams in one unit of a food ("1 can" = 595 g)
@app.route("/nutrition/fix_size", methods=['POST'])
@login_required
def nutrition_fix_size():
    recipe_id = request.form.get('recipe_id', '')
    fdc_id = request.form.get('fdc_id')
    unit = request.form.get('unit')
    grams = request.form.get('grams')
    try:
        description = nutrition.save_size(request_db.connection(), fdc_id, unit, grams, session.get('user_email'))
    except nutrition.FixError as e:
        return nutrition_fixed(recipe_id, str(e))
    activity_log.info(f'{"NUTRITION":<8} by {session.get("user_email")} - 1 {unit} of {description} ({fdc_id}) '
                      f'= {grams} g')
    flash(f"Saved: 1 {unit} of {description} = {grams} g, for every recipe", "success")
    return nutrition_fixed(recipe_id, None)


# A fix for every recipe: a food typed in from its nutrition label
@app.route("/nutrition/fix_label", methods=['POST'])
@login_required
def nutrition_fix_label():
    recipe_id = request.form.get('recipe_id', '')
    name = (request.form.get('name') or '').strip(" .").lower()
    try:
        row = nutrition.save_label(request_db.connection(), name, request.form, session.get('user_email'))
    except nutrition.FixError as e:
        return nutrition_fixed(recipe_id, str(e))
    serving = f"{row['serving']} = " if row['serving'] else ""
    activity_log.info(f'{"NUTRITION":<8} by {session.get("user_email")} - "{name}" -> label "{row["food_name"]}" '
                      f'({serving}{row["serving_grams"]:g} g, {row["calories"]:g} cal)')
    flash(f'Every recipe now counts "{name}" as {row["food_name"]}, from its label', "success")
    return nutrition_fixed(recipe_id, None)


def load_history(recipe_id):
    """The recipe's versions, oldest first, or None if it has no record."""
    recipe_db = RecipeDB(request_db.connection())
    current = recipe_db.get_recipe_by_id(recipe_id)
    rows = recipe_db.get_recipe_history(recipe_id)
    if current is None:
        return None   # deleted recipes aren't shown (yet)
    return recipe_history.build_versions(rows, current)


@app.route("/recipe_history")
@login_required
def history():
    recipe_id = request.args.get('recipe_id', '')
    versions = load_history(recipe_id)
    if not versions:
        flash("Recipe not found", "danger")
        return redirect(url_for('index'))

    timeline = []
    previous = None
    for version in versions:
        timeline.append((version, recipe_history.summary(previous, version['recipe'])))
        previous = version['recipe']
    timeline.reverse()   # newest first

    return render_template('recipe_history.html', recipe=versions[-1]['recipe'],
                           page_title="History: " + str(versions[-1]['recipe'].get('name')),
                           recipe_id=recipe_id, timeline=timeline)


@app.route("/recipe_diff")
@login_required
def recipe_diff():
    recipe_id = request.args.get('recipe_id', '')
    versions = load_history(recipe_id)
    if not versions:
        flash("Recipe not found", "danger")
        return redirect(url_for('index'))

    try:
        number = int(request.args.get('version', len(versions)))
    except ValueError:
        number = len(versions)
    number = min(max(number, 1), len(versions))

    version = versions[number - 1]
    # the version before it (the first version has none)
    previous = None
    previous_recipe = None
    if number > 1:
        previous = versions[number - 2]
        previous_recipe = previous['recipe']
    changes = recipe_history.compare(previous_recipe, version['recipe'])

    return render_template('recipe_diff.html', recipe_id=recipe_id, recipe=versions[-1]['recipe'],
                           page_title="Changes: " + str(versions[-1]['recipe'].get('name')),
                           version=version, previous=previous, changes=changes,
                           version_count=len(versions))


@app.route("/import_recipe", methods=['POST', 'GET'])
@login_required
def import_recipe():
    # The address of the recipe page to import
    recipe_url = request.form.get('recipe_url')
    author = session.get('user_email')

    if recipe_url:
        recipe_url = recipe_url.strip()
        blocked = ("That address can't be imported - use a recipe's web address "
                   "(starting http:// or https://)")
        if not url_is_allowed(recipe_url):
            flash(blocked, "danger")
            return render_template('import_recipe.html', page_title="Import Recipe")

        try:
            recipe_json = scrape_url(recipe_url, author)
        except BlockedAddressError as e:        # it redirected somewhere private
            app.logger.warning(f"Recipe import blocked for {recipe_url}: redirected to {e}")
            flash(blocked, "danger")
            return render_template('import_recipe.html', page_title="Import Recipe")
        except Exception as e:
            app.logger.warning(f"Recipe import failed for {recipe_url}: {e}")
            recipe_json = None

        if recipe_json is None:
            flash("Couldn't find a recipe at that URL", "danger")
            return render_template('import_recipe.html', page_title="Import Recipe")

        return editor_page(recipe_json, saved=False, page_title="Import Recipe", imported=True)

    # Show the import page
    return render_template('import_recipe.html', page_title="Import Recipe")


@app.route("/update_tags", methods=['POST'])
@login_required
def update_tags():
    # Anyone logged in may tag any recipe - but only with the site's tags
    # (Admin > Tags), and only a recipe that exists
    recipe_id = request.form.get('recipe_id', '')
    chosen = request.form.getlist('selectedTags[]')
    known = {name for name, _, _ in tags.all_tags(request_db.connection())}

    recipe_db = RecipeDB(request_db.connection())
    if recipe_db.get_recipe_by_id(recipe_id) is None:
        flash("Recipe not found", "danger")
        return redirect(url_for('index'))
    recipe_db.update_recipe_tags(recipe_id, [t for t in chosen if t in known])

    return redirect(url_for('view', recipe_id=recipe_id))


@app.route("/login")
def login():
    return render_template('login.html', page_title="Login")


@app.route("/logout")
def logout():
    # Forget who was logged in
    session.clear()
    return redirect(url_for('index'))


@app.route("/auth_user", methods=['POST'])
def auth_user():
    user_email = (request.form.get('user_email') or '').strip()
    password = request.form.get('password') or ''

    user_db = UserDB(request_db.connection())
    if user_db.recent_login_failures(user_email, config.LOGIN_PAUSE_MINUTES) >= config.MAX_LOGIN_FAILURES:
        flash(f"Too many failed attempts - try again in {config.LOGIN_PAUSE_MINUTES} minutes", "danger")
        return redirect(url_for('login'))

    success = user_db.authenticate(user_email, password)
    user = None
    if success:
        user = user_db.get_user(user_email)
        user_db.clear_login_failures(user_email)
    else:
        user_db.record_login_failure(user_email)

    if not success:
        flash("Incorrect Username or Password", "danger")
        return redirect(url_for('login'))

    if not user['active']:
        flash("This account has been deactivated - ask an admin", "danger")
        return redirect(url_for('login'))

    start_session(user)

    flash("Successfull Login", "success")
    return redirect(url_for('index'))


@app.route("/change_password", methods=['POST', 'GET'])
@login_required
def change_password():
    if request.method == 'GET':
        return render_template('change_password.html', page_title="Change Password",
                               min_password=config.MIN_PASSWORD_LENGTH)

    user_email = session.get('user_email')
    current = request.form.get('current_password') or ''
    password = request.form.get('password') or ''
    confirm = request.form.get('confirm_password')

    def again(message):
        flash(message, "danger")
        return redirect(url_for('change_password'))

    if len(password) < config.MIN_PASSWORD_LENGTH:
        return again(f"New password must be at least {config.MIN_PASSWORD_LENGTH} characters")
    if confirm is not None and confirm != password:
        return again("New passwords don't match")

    user_db = UserDB(request_db.connection())
    if not user_db.authenticate(user_email, current):
        return again("Current password is incorrect")
    user_db.update_password(user_email, password)

    flash("Sucessfully changed password", "success")
    return redirect(url_for('logout'))


# ---------------------------------------------------------------- OurGroceries
# Each person can link their OurGroceries account and pick a shopping list;
# the recipe page then sends the ingredients they tick to that list
# (helpers/ourgroceries.py talks to OurGroceries, helpers/grocery_links.py
# keeps each person's link)
MAX_GROCERY_ITEMS = 100
MAX_GROCERY_ITEM_LENGTH = 200


@app.route("/ourgroceries", methods=['GET', 'POST'])
@login_required
def ourgroceries_page():
    con = request_db.connection()
    user_email = session['user_email']
    link = grocery_links.get(con, user_email)

    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'link':
            og_email = (request.form.get('og_email') or '').strip()
            password = request.form.get('og_password') or ''
            if not og_email or not password:
                flash("Enter your OurGroceries email and password", "danger")
                return redirect(url_for('ourgroceries_page'))
            try:
                auth, team_id = ourgroceries.sign_in(og_email, password)
            except ourgroceries.OurGroceriesError as e:
                flash(str(e), "danger")
                return redirect(url_for('ourgroceries_page'))
            grocery_links.save_sign_in(con, user_email, og_email, auth, team_id)
            log_user_activity("GROCERY", user_email, "linked OurGroceries")
            flash("Linked to OurGroceries - now pick the list ingredients go to", "success")
        elif action == 'choose_list' and link:
            list_id = request.form.get('list_id') or ''
            # The name comes from OurGroceries, not the form, so it's always right
            names = {}
            try:
                for item in ourgroceries.shopping_lists(link['auth'], link['team_id']):
                    names[item['id']] = item['name']
            except ourgroceries.OurGroceriesError as e:
                flash(str(e), "danger")
                return redirect(url_for('ourgroceries_page'))
            if list_id not in names:
                flash("Pick one of your lists", "danger")
                return redirect(url_for('ourgroceries_page'))
            grocery_links.choose_list(con, user_email, list_id, names[list_id])
            flash(f"Ticked ingredients will go to {names[list_id]}", "success")
        elif action == 'unlink':
            grocery_links.remove(con, user_email)
            log_user_activity("GROCERY", user_email, "unlinked OurGroceries")
            flash("Unlinked from OurGroceries", "success")
        return redirect(url_for('ourgroceries_page'))

    # Linked: show their lists to choose from (straight from OurGroceries)
    lists = []
    problem = None
    signed_out = False
    if link:
        try:
            lists = ourgroceries.shopping_lists(link['auth'], link['team_id'])
        except ourgroceries.SignedOut:
            signed_out = True
        except ourgroceries.OurGroceriesError as e:
            problem = str(e)
    return render_template('ourgroceries.html', page_title="OurGroceries", link=link, lists=lists,
                           problem=problem, signed_out=signed_out)


@app.route("/ourgroceries/add", methods=['POST'])
@login_required
def ourgroceries_add():
    recipe_id = request.form.get('recipe_id', '')
    back = url_for('view', recipe_id=recipe_id) + "#ingredients"
    link = grocery_links.get(request_db.connection(), session['user_email'])
    if not link or not link['list_id']:
        flash("Link OurGroceries and pick a list first", "danger")
        return redirect(url_for('ourgroceries_page'))

    lines = []
    for text in request.form.getlist('grocery_item'):
        text = tidy(text)[:MAX_GROCERY_ITEM_LENGTH]
        if text:
            lines.append(text)
    if not lines:
        flash("Tick the ingredients you want to add first", "warning")
        return redirect(back)
    if len(lines) > MAX_GROCERY_ITEMS:
        flash(f"That's more than {MAX_GROCERY_ITEMS} items - add them in smaller batches", "danger")
        return redirect(back)

    # Just the ingredient names ("2 cups flour" -> "flour"), each once
    items = []
    seen = set()
    for line in lines:
        name = scaling.ingredient_name(line)
        if name.lower() not in seen:
            seen.add(name.lower())
            items.append(name)

    # Each item says which recipe it's for
    recipe_json = RecipeDB(request_db.connection()).get_recipe_by_id(recipe_id)
    note = ""
    if recipe_json and recipe_json.get('name'):
        note = f"For {recipe_json['name']}"

    try:
        ourgroceries.add_items(link['auth'], link['team_id'], link['list_id'], items, note)
    except ourgroceries.SignedOut:
        flash("OurGroceries has signed this site out - link your account again", "danger")
        return redirect(url_for('ourgroceries_page'))
    except ourgroceries.OurGroceriesError as e:
        flash(f"Nothing was added: {e}", "danger")
        return redirect(back)

    if len(items) == 1:
        count = "1 item"
    else:
        count = f"{len(items)} items"
    flash(f"Added {count} to {link['list_name']}", "success")
    return redirect(back)


# Tags (Admin menu): add tags, change their colors, delete them
@app.route("/tags", methods=['POST', 'GET'])
@admin_required("manage tags")
def tags_page():
    if request.method == 'GET':
        return render_template('tags.html', page_title="Tags", tags=tags.all_tags(request_db.connection()),
                               choices=config.TAG_COLOR_CHOICES, default_color=tags.DEFAULT_COLOR,
                               name_max=tags.NAME_MAX)

    def back(message, category="danger"):
        flash(message, category)
        return redirect(url_for('tags_page'))

    def log(text):
        activity_log.info(f'{"TAG":<8} by {session.get("user_email")} - {text}')

    color = request.form.get('tag_color') or tags.DEFAULT_COLOR
    if color not in config.TAG_COLOR_CHOICES:
        return back("Pick one of the colors")
    color_name = config.TAG_COLOR_CHOICES[color]

    if 'delete_tag' in request.form:
        name = tags.find(request_db.connection(), request.form.get('delete_tag') or '')
        if name is None:
            return back("That tag isn't there any more")
        recipe_db = RecipeDB(request_db.connection())
        recipe_db.delete_tag(name)
        log(f"deleted {name}")
        return back(f"Deleted {name}", "success")

    if 'create_tag' in request.form:
        name = tidy(request.form.get('create_tag'))
        if not name:
            return back("Give the tag a name")
        if len(name) > tags.NAME_MAX:
            return back(f"Keep tag names to {tags.NAME_MAX} characters or fewer")
        existing = tags.find(request_db.connection(), name)
        if existing:
            return back(f"There's already a tag called {existing}")
        tags.add(request_db.connection(), name, color)
        log(f"added {name} ({color_name})")
        return back(f"Added {name}", "success")

    if 'recolor_tag' in request.form:
        name = tags.find(request_db.connection(), request.form.get('recolor_tag') or '')
        if name is None:
            return back("That tag isn't there any more")
        tags.set_color(request_db.connection(), name, color)
        log(f"{name} color -> {color_name}")
        return back(f"{name} is now {color_name.lower()}", "success")

    return back("Unknown action")


@app.route("/users", methods=['POST', 'GET'])
@admin_required("manage users")
def users_page():
    if request.method == 'GET':
        user_db = UserDB(request_db.connection())
        users = user_db.get_users()
        edit_user = user_db.get_user(request.args.get('user', ''))
        return render_template('users.html', users=users, edit_user=edit_user, page_title="Users",
                               roles=config.USER_ROLES, min_password=config.MIN_PASSWORD_LENGTH)

    action = request.form.get('action')
    user_email = (request.form.get('user_email') or '').strip()
    user_name = (request.form.get('user_name') or '').strip()
    user_role = request.form.get('user_role')
    password = request.form.get('password') or ''
    is_self = user_email.lower() == session.get('user_email', '').lower()

    def back(message, category="danger", to_user=None):
        flash(message, category)
        return redirect(url_for('users_page', user=to_user) if to_user else url_for('users_page'))

    if action in ('create', 'update') and user_role not in config.USER_ROLES:
        return back("Choose a role", to_user=user_email if action == 'update' else None)
    if action in ('create', 'reset_password') and len(password) < config.MIN_PASSWORD_LENGTH:
        return back(f"Password must be at least {config.MIN_PASSWORD_LENGTH} characters",
                    to_user=user_email if action == 'reset_password' else None)

    user_db = UserDB(request_db.connection())
    if action == 'create':
        if '@' not in user_email or not user_name:
            return back("Enter an email address and a name")
        if not user_db.create_user(user_email, user_name, user_role, password):
            return back(f"A user with email {user_email} already exists")
        log_user_activity("ADDED", user_email, f"{user_name}, {user_role}")
        return back(f"Added {user_name} - give them their password so they can log in", "success")

    user = user_db.get_user(user_email)
    if user is None:
        return back("User not found")

    if action == 'update':
        active = request.form.get('active') == 'on'
        if not user_name:
            return back("Name can't be blank", to_user=user['email'])
        if is_self and (not active or user_role != 'admin'):
            return back("You can't deactivate yourself or remove your own admin role", to_user=user['email'])
        user_db.update_user(user['email'], user_name, user_role, active)
        changes = [f"{label} {old} -> {new}" for label, old, new in [
           ("name", user['name'], user_name),
           ("role", user['role'], user_role),
           ("active", user['active'], active)] if old != new]
        if changes:
            log_user_activity("EDITED", user['email'], ", ".join(changes))
        return back(f"Saved {user_name}", "success")

    if action == 'reset_password':
        user_db.update_password(user['email'], password)
        log_user_activity("PASSWORD", user['email'], "reset by admin")
        return back(f"Password reset for {user['name']} - let them know the new one", "success")

    return back("Unknown action")


# Site Settings: the site name, welcome line, and the recipe page switches
# On/off switches on the Site Settings page: setting -> words for the activity log
SITE_SWITCHES = {"scaling_on": "scale buttons", "smart_scaling_on": "Smart scaling",
                 "nutrition_on": "nutrition estimate"}


@app.route("/site_settings", methods=['GET', 'POST'])
@admin_required("change site settings")
def site_settings_page():
    current = current_site_settings()

    def show(site_name, home_intro, switches):
        return render_template('site_settings.html', page_title="Site Settings",
                               site_name=site_name, home_intro_text=home_intro, switches=switches,
                               scaler_installed=scaling.available(), nutrition_installed=nutrition.available(),
                               https=config.HTTPS, settings_file=config.SETTINGS_FILE)

    if request.method == 'GET':
        switches = {key: current[key] for key in SITE_SWITCHES}
        return show(current['site_name'], current['home_intro'], switches)

    site_name = tidy(request.form.get('site_name'))
    home_intro = tidy(request.form.get('home_intro'))
    # A ticked checkbox sends "1"; an unticked one sends nothing
    switches = {key: request.form.get(key) == "1" for key in SITE_SWITCHES}
    problem = site_text_problem(site_name, home_intro)
    if problem:
        flash(problem, "danger")
        return show(site_name, home_intro, switches)

    changes = []
    if site_name != current['site_name']:
        changes.append(f"site name {current['site_name']!r} -> {site_name!r}")
    if home_intro != current['home_intro']:
        changes.append("welcome line changed")
    for key, words in SITE_SWITCHES.items():
        if switches[key] != current[key]:
            if switches[key]:
                changes.append(f"{words} on")
            else:
                changes.append(f"{words} off")

    site_settings.save(request_db.connection(), site_name=site_name, home_intro=home_intro, **switches)
    if changes:
        activity_log.info(f'{"SETTINGS":<8} by {session.get("user_email")} - {"; ".join(changes)}')
        flash("Saved site settings", "success")
    else:
        flash("Nothing changed", "info")
    return redirect(url_for('site_settings_page'))


# Printable Cookbook: its title page, and rebuilding it (only when asked)
COOKBOOK_TEXT_MAX = {"cookbook_title": 80, "cookbook_subtitle": 120, "cookbook_dedication": 300}


@app.route("/cookbook_settings", methods=['GET', 'POST'])
@admin_required("build the cookbook")
def cookbook_settings_page():
    pdf = config.COOKBOOK_PDF

    def log(message):
        activity_log.info(f'{"COOKBOOK":<8} by {session.get("user_email")} - {message}')

    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'build':
            if not cookbook.can_build():
                flash("This server can't build the cookbook: WeasyPrint isn't installed", "danger")
            else:
                try:
                    started = cookbook.start(config.DB_PATH, pdf, config.ACTIVITY_LOG, session.get('user_email'))
                except OSError as e:
                    app.logger.exception("Couldn't start the cookbook build")
                    flash(f"Couldn't start building the cookbook: {e}", "danger")
                else:
                    if started:
                        log("rebuild started")
                        flash("Building the cookbook - this takes a minute or two", "info")
                    else:
                        flash("The cookbook is already being built", "info")
        elif action == 'save':
            words = {key: tidy(request.form.get(key)) for key in COOKBOOK_TEXT_MAX}
            if not words['cookbook_title']:
                flash("Give the cookbook a title", "danger")
            elif any(len(words[key]) > most for key, most in COOKBOOK_TEXT_MAX.items()):
                flash("That's too long for the title page", "danger")
            else:
                current = current_site_settings()
                if any(words[key] != current[key] for key in words):
                    site_settings.save(request_db.connection(), **words)
                    log("title page changed")
                    flash("Saved the title page - rebuild the cookbook to use it", "success")
                else:
                    flash("Nothing changed", "info")
        return redirect(url_for('cookbook_settings_page'))

    # What the page shows about the current book (checking for a build in
    # progress first: one that died is recorded as failed)
    in_progress = cookbook.building(pdf)
    served = current_cookbook()
    last = cookbook.last_build(pdf)
    book = None
    if served:
        book = {"built": datetime.fromtimestamp(os.path.getmtime(served)),
                "size": os.path.getsize(served),
                "from_pc": served != pdf,
                "recipes": None,
                "changes": None}
        # what's in it and what's changed since are only known for books built here
        if served == pdf:
            book["recipes"] = last.get("recipes")
            if last.get("fingerprint"):
                sections = cookbook.load_sections(config.DB_PATH)
                book["changes"] = cookbook.changes_since(
                   last["fingerprint"], sections, cookbook.title_page(config.DB_PATH))

    if in_progress:
        started = datetime.fromisoformat(in_progress["started"])
        in_progress["seconds"] = max(0, int((datetime.now() - started).total_seconds()))

    # the last build failed (and nothing has been built since)
    failed = None
    if last.get("failed", "") >= last.get("built", ""):
        failed = last.get("error")

    return render_template('cookbook_settings.html', page_title="Printable Cookbook",
                           book=book, building=in_progress, failed=failed,
                           failed_at=last.get("failed"), can_build=cookbook.can_build(),
                           words=current_site_settings(), text_max=COOKBOOK_TEXT_MAX)


# Download Everything: every recipe (schema.org JSON) and the cookbook in one
# ZIP, so the family keeps its recipes if the site goes away (helpers/export.py)
@app.route("/download_everything")
@admin_required("download everything")
def download_everything_page():
    con = request_db.connection()
    recipe_count = len(RecipeDB(con).get_all_recipes())
    picture_count = len(recipe_images.all_images(con))
    built = None
    pdf = current_cookbook()
    if pdf:
        built = datetime.fromtimestamp(os.path.getmtime(pdf))
    return render_template('download_everything.html', page_title="Download Everything",
                           recipe_count=recipe_count, picture_count=picture_count, cookbook_built=built)


@app.route("/download_everything/zip")
@admin_required("download everything")
def download_everything_zip():
    def recipe_url(recipe_id):
        return url_for('view', recipe_id=recipe_id, _external=True)

    recipes = export.all_recipes(request_db.connection(), recipe_url, get_user_name)
    settings = current_site_settings()
    # A temporary file rather than memory: the cookbook PDF can be large
    zip_file = tempfile.TemporaryFile()
    pictures = export.original_pictures(request_db.connection(), config.RECIPE_IMAGE_DIR)
    export.write_zip(zip_file, recipes, settings["site_name"], current_cookbook(), settings["cookbook_title"],
                     pictures)
    zip_file.seek(0)
    activity_log.info(f'{"DOWNLOAD":<8} everything ({len(recipes)} recipes) by {session.get("user_email")}')
    name = f'{export.safe_file_name(settings["site_name"])} {datetime.now():%Y-%m-%d}.zip'
    return send_file(zip_file, mimetype="application/zip", as_attachment=True, download_name=name)


# Recipe Categories: add, rename (or merge), reorder and remove
@app.route("/recipe_categories", methods=['GET', 'POST'])
@admin_required("manage recipe categories")
def recipe_categories_page():
    if request.method == 'GET':
        listed = current_categories()
        counts = categories.recipe_counts(request_db.connection())
        rows = [(name, categories.count_for(name, counts)) for name in listed]
        return render_template('recipe_categories.html', page_title="Recipe Categories", rows=rows,
                               not_listed=categories.not_listed(request_db.connection()), name_max=categories.NAME_MAX)

    action = request.form.get('action')
    name = request.form.get('name') or ''
    new_name = tidy(request.form.get('new_name'))
    move_to = request.form.get('move_to') or ''
    listed = current_categories()
    current = categories.matching(name, listed)

    def back(message, category="danger"):
        flash(message, category)
        return redirect(url_for('recipe_categories_page'))

    def log(message):
        activity_log.info(f'{"CATEGORY":<8} by {session.get("user_email")} - {message}')

    def recipes(n):
        return recipe_history.plural(n, "recipe")

    if action in ('add', 'rename'):
        if not new_name:
            return back("Enter a category name")
        if len(new_name) > categories.NAME_MAX:
            return back(f"Keep category names to {categories.NAME_MAX} characters or fewer")

    if action == 'add':
        if categories.matching(new_name, listed):
            return back(f"There's already a category called {categories.matching(new_name, listed)}")
        categories.add(request_db.connection(), new_name)
        log(f'added "{new_name}"')
        return back(f"Added {new_name}", "success")

    if action == 'rename':
        if current is None:
            return back("That category isn't on the list")
        if new_name == current:
            return back("Nothing changed", "info")
        other = categories.matching(new_name, listed)
        moved = categories.rename(request_db.connection(), current, new_name)
        if other and other != current:
            log(f'merged "{current}" into "{other}" ({recipes(moved)})')
            return back(f"Merged {current} into {other} - {recipes(moved)} moved", "success")
        log(f'renamed "{current}" to "{new_name}" ({recipes(moved)})')
        return back(f"Renamed {current} to {new_name} - {recipes(moved)} updated", "success")

    if action in ('up', 'down'):
        if current is not None:
            if action == 'up':
                categories.move(request_db.connection(), current, -1)
            else:
                categories.move(request_db.connection(), current, 1)
        return redirect(url_for('recipe_categories_page'))

    if action == 'remove':
        # a listed category, or one recipes use that isn't on the list
        off_list = {n.lower(): n for n in categories.not_listed(request_db.connection())}
        target = current or off_list.get(name.lower())
        if target is None:
            return back("That category isn't on the list")
        in_use = categories.count_for(target, categories.recipe_counts(request_db.connection()))
        destination = categories.matching(move_to, listed)
        if in_use and (destination is None or destination == current):
            return back(f"Choose where {target}'s {recipes(in_use)} should go")
        if current and len(listed) == 1:
            return back("The site needs at least one category")
        moved = categories.remove(request_db.connection(), target, destination if in_use else None)
        if moved:
            log(f'removed "{target}", {recipes(moved)} moved to "{destination}"')
            return back(f"Removed {target} - {recipes(moved)} moved to {destination}", "success")
        log(f'removed "{target}"')
        return back(f"Removed {target}", "success")

    return back("Unknown action")


if __name__ == "__main__":
    app.run(debug=True)
