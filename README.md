# Family Recipes

[![Tests](https://github.com/davidspurling/family-recipes/actions/workflows/tests.yml/badge.svg)](https://github.com/davidspurling/family-recipes/actions/workflows/tests.yml)

A small, private-feeling website for one family's recipes: everyone can find
them, add their own, leave notes, and print them - from any phone or computer.

**Built with:** Python 3.12, Flask, SQLite, Jinja templates, Bootstrap 4,
jQuery, WeasyPrint (PDF cookbook), Pillow (pictures), Gunicorn, and pytest (767 tests).

**In use:** it has run our family's real recipe collection since 2015 -
about 400 recipes shared across several households.

## Screenshots

From the demo site (made-up recipes and people - see
[Try it on your computer](#try-it-on-your-computer)).

| | |
|---|---|
| ![Home page: recently added and most visited recipes, and tags](docs/screenshots/home.png) | ![A recipe: ingredients with checkboxes, numbered steps, the family story and comments](docs/screenshots/recipe.png) |
| **Home page** - recently added, most visited, tags | **A recipe** - tick off ingredients while cooking, family story, comments |
| ![The recipe editor with section headings and numbered steps](docs/screenshots/editor.png) | ![A recipe's history: what changed between two versions](docs/screenshots/history.png) |
| **Editing** - section headings, numbered steps | **History** - every change kept, word by word |

![A printable 4×6 recipe card](docs/screenshots/card.png)

**Recipe cards** - print any recipe on a 4×6 or 5×7 card, with a gift note.

## Why this exists

Every household in our family used to have its own printed binder of family
recipes. The binders never stayed in sync: someone would tweak a recipe or
add a new one, and the other copies wouldn't get it. Finding "the right
version" meant phoning around.

This site replaced the binders. There's one copy of every recipe, everyone
sees the same version, and anyone can still print a page, a recipe card or the
whole book when they want paper in the kitchen.

It was also a project for learning [Flask](https://flask.palletsprojects.com/),
so the code favors being easy to read and change over being clever.

## What it does

**Finding and cooking**
- Recipes by category (Desserts, Soups, ...), by colored tag, or by search
- Home page shows the newest and most viewed recipes
- Cooking-friendly recipe page: tick off ingredients, tap steps to gray them
  out, and the screen stays on while the recipe is open
- Section headings within a recipe ("Cake", "Frosting")
- A family story with each recipe - where it came from, who made it
- A picture of the original: a photo or scan of the handwritten card or
  cookbook page, kept with the typed recipe
- An optional nutrition estimate from USDA food data, per serving, with
  each ingredient line's match shown; logged-in family can fix a wrong
  match once for every recipe (needs
  [recipe-nutrition](https://github.com/davidspurling/recipe-nutrition) and
  its USDA food file, set with `RECIPE_NUTRITION_DB`)
- Send ingredients to [OurGroceries](https://www.ourgroceries.com/): each
  person links their account and picks a shopping list (account menu >
  OurGroceries), then ticks ingredients on a recipe and presses "Add ticked".
  OurGroceries has no public API, so this uses the same requests as their
  web site and may need fixing if they change it. The site keeps the
  sign-in OurGroceries gives back, never the OurGroceries password.

**Adding recipes**
- Type them in, or import from a recipe website by pasting its address
  (the site reads the recipe data that most recipe websites publish)
- Each recipe's history is kept: see every change, who made it, and what
  changed; deleted recipes can be restored by an admin

**Printing**
- Recipe pages print cleanly, styled like a cookbook page
- Printable recipe cards (4×6, 5×7, or on letter paper to cut out), with an
  optional "From the kitchen of ..." and gift note
- A whole printable cookbook (PDF) with a title page, contents and category
  dividers - rebuilt from the admin menu whenever you like
- "Download everything": every recipe with its tags and comments as
  schema.org JSON (the standard format other recipe apps read), plus the
  cookbook PDF and the pictures of the original recipes, in one ZIP - so the
  family keeps its recipes if the site ever goes away. No accounts or email
  addresses are included.

**Family features**
- Comments on recipes ("I used half the sugar - still great!"), visible only
  to logged-in family
- Two kinds of account: family members add recipes and edit their own;
  admins can edit anything and manage users, tags, categories and the site name

## Is it right for you?

This suits a family (or a small group) that wants **one shared, simple
collection** and has **someone comfortable running a small website** -
installing Python, copying files to a server, setting up a daily backup.

Another recipe app is probably a better fit if you:

- **Want meal planning, shopping lists, nutrition or scaling servings.**
  This site deliberately does none of that. Self-hosted apps such as
  [Mealie](https://mealie.io/) and [Tandoor Recipes](https://tandoor.dev/)
  do, and are actively developed by larger teams.
- **Don't want to run a server at all.** A paid app like
  [Paprika](https://www.paprikaapp.com/) syncs between devices for you, and
  a shared folder of documents works surprisingly well for a few people.
- **Need recipes to be private.** Here, anyone with the address can *read*
  recipes (only adding, editing and comments need a login). That's handy for
  sharing a recipe with a friend, but it isn't the place for anything secret.
- **Want photos of every dish.** A recipe can carry a picture of its
  original card, but the site isn't built around food photos.
- **Want a phone app** that works offline. This is a website; it works on
  phones, but needs a connection.

## Design decisions

- **Plain, server-built pages.** Flask builds each page on the server
  (Jinja templates, Bootstrap for layout, very little JavaScript). It's simple
  to understand, fast on old phones, and there's no build step.
- **One SQLite database file.** No database server to run or pay for, and a
  backup is just a copy of one file. A family's traffic is tiny, so SQLite is
  plenty.
- **Recipes stored in the format recipe websites use.** Each recipe is saved
  as [schema.org Recipe](https://schema.org/Recipe) JSON, the same format
  recipe sites publish - which is what makes importing from them work.
- **History kept by the database itself.** A database trigger saves the old
  version whenever a recipe changes or is deleted, so nothing is lost even if
  the site's code has a bug.
- **Headings are part of the text.** A section heading is stored as a line
  written `***Frosting***`. Nobody types the stars - the editor has a heading
  button - but it keeps recipes a simple list of lines that every page,
  printout and import understands.
- **Printing done carefully, not as an afterthought.** Many family members
  still cook from paper, so printouts get as much attention as the screens.
  The cookbook PDF is made with [WeasyPrint](https://weasyprint.org/), as a
  separate background program (a big book takes a minute or two), and only
  when an admin asks - never automatically. It includes the open-license
  Lora font so it looks the same on any server.
- **Settings in one data folder.** The database, pictures, activity log,
  secret key and optional `settings.toml` all live in one folder, so moving or backing
  up the site means one folder. The site name, categories and tags are
  changed from the admin menu, not config files.
- **Security basics built in:** slow salted password hashes (scrypt),
  a pause after repeated wrong passwords, protection against forged forms,
  secure login cookies, logins ending when a password changes, and recipe
  imports that refuse addresses on the server's own network.
- **Pictures made safe on upload.** Every picture of an original recipe is
  opened and saved again with [Pillow](https://python-pillow.org/): anything
  that isn't really a picture is refused, phone photos are turned the right
  way up and shrunk to a size that's quick to load but still shows the
  handwriting, and the hidden data phones add - including where the photo
  was taken - is left out. The pictures are files beside the database, not
  inside it, so the database stays small.
- **Honest view counts.** A view is counted by a tiny script on the recipe
  page, once per visit, so search engines and scrapers don't inflate the
  "most viewed" list.

## Running your own copy

You'll need **Python 3.12 or newer**.

### Try it on your computer

```sh
git clone https://github.com/davidspurling/family-recipes.git
cd family-recipes
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip ...
```

**A demo with recipes already in it** (made-up recipes, people, tags and
comments, from [`scripts/demo_data.json`](scripts/demo_data.json)):

```sh
.venv/bin/python scripts/make_demo_site.py        # makes demo_data/
RECIPE_DATA_DIR=demo_data .venv/bin/flask --app app run
```

Open <http://127.0.0.1:5000> and log in as `rose@example.com` (an admin) or
`sam@example.com`, password `demo-recipes`. Delete `demo_data/` to start the
demo over. On Windows, `windows\demo_server.bat` does both steps and runs the
demo at <http://127.0.0.1:5001> instead, so it can run next to a real site.

**Your own, empty site:**

```sh
.venv/bin/flask --app app run                     # Windows: .venv\Scripts\flask ...
```

The first visit shows a setup page where you name the site and create the
first admin account. Everything the site stores goes in the `data/` folder.

### Put it on the internet

The live family site runs on [NearlyFreeSpeech.NET](https://www.nearlyfreespeech.net/),
a pay-as-you-go host, for a few dollars a month. Any host that can run a
Python web app will do. In outline:

1. Copy the project to the server and install the requirements in a virtual
   environment there (`python3 -m venv .venv`, then
   `.venv/bin/pip install -r requirements.txt`).
2. Copy [`server.env.example`](server.env.example) to `server.env` and set
   this server's details: where the data lives, https, the port. Keep the
   data **outside** any folder the web server shares publicly, and somewhere
   the site can write to.
3. Start the site with [`run.sh`](run.sh) - have your host's process manager
   (or systemd) run it, so it starts again after a reboot. After changing
   `server.env`, stop the site and start it again (a reload keeps the old
   settings).
4. Serve it over **https** and set `RECIPE_HTTPS=1` in `server.env`, so login
   cookies are never sent unencrypted.
5. Set up daily backups (below).
6. Optional: give the site its own icons. The built-in one is an open
   cookbook; put your own six files (same names as in `static/images`) in a
   folder and set `RECIPE_ICON_DIR` in `server.env`.

Locked out? `python3 scripts/reset_password.py <database file> <email>` sets
a new password from the server's command line.

### Backups

[`scripts/backup_db.sh`](scripts/backup_db.sh) makes a safe copy of the
database (even while the site is in use), checks the copy is readable, and
deletes copies older than two weeks. It also copies any new pictures of
original recipes into the backup folder (a picture never changes, so one
copy each is enough). It reads where things are from
`server.env` (`RECIPE_BACKUP_DIR`, `RECIPE_BACKUP_KEEP_DAYS`). It needs the
`sqlite3` command, which most Linux hosts have.

Run it once a day with whatever scheduler you have:

- **cron** (most Linux servers) - `crontab -e` and add a line like this one,
  for 3 am every day:
  ```
  0 3 * * * /path/to/the/site/scripts/backup_db.sh
  ```
- **A hosting control panel** - most have "scheduled tasks" or "cron jobs";
  give it the full path to `scripts/backup_db.sh` and a daily schedule. (On
  NearlyFreeSpeech: Sites > Scheduled Tasks.)
- **systemd** - a `.timer` with `OnCalendar=daily` that runs the script.

Run it by hand once first to check it works: it prints where it saved the
copy, or what went wrong. Backups on the same server don't help if the
server itself is lost, so now and then copy the newest one somewhere else
(your own computer, for example). A backup holds everything, including
everyone's email address and password hash - keep it private.

To restore, stop the site, copy a backup over the database file (named by
`RECIPE_DB`), and start the site again.

### Extras (Windows helper scripts)

These are what the family site uses day to day, in the `windows/` folder;
they're optional. Run them from the project folder, e.g. `windows\deploy.bat`.

- `deploy.bat` uploads changed files with [WinSCP](https://winscp.net/)
  (copy `deploy.config.example.psd1` to `deploy.config.psd1`, next to it,
  and fill it in).
- `make_cookbook.bat` builds the printable cookbook PDF on the PC, for a
  server where WeasyPrint can't be installed.
- `dev_server.bat` runs the site locally against a copy of the live database
  in `local_data/`.
- `get_live_db.bat` downloads a fresh copy of the live database into
  `local_data/recipe.db` (same settings as `deploy.bat`), checks it, and
  keeps the old copy in `local_data/backups/`.
- `demo_server.bat` runs the demo site (made-up recipes) in `demo_data/`,
  making it first if needed, at http://127.0.0.1:5001 (beside `dev_server.bat`).
- `test.bat` runs the tests.

## Tests

```sh
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -n 4
```

`-n 4` runs four tests at a time; leave it out when running a single test
file. The tests use throwaway databases and never touch real data or the
internet.

The code is checked with [Ruff](https://docs.astral.sh/ruff/) (settings in
[`ruff.toml`](ruff.toml)):

```sh
.venv/bin/ruff check .
```

GitHub Actions runs both on every push, on Python 3.12 like the live server
([`.github/workflows/tests.yml`](.github/workflows/tests.yml)); the badge at
the top shows the latest result.

## Project layout

Each kind of file has one home:

| Path | What's there |
|---|---|
| `app.py` | Every page and action |
| `config.py` | Settings and where data is kept |
| `run.sh`, `server.env.example` | Starting the site on a server, and that server's own settings (copied to `server.env`, not in git) |
| `helpers/` | Everything else the site does, one module per subject: recipes and their history, pictures of original recipes, users, tags, categories, site settings, importing, the printable cookbook, the download-everything ZIP, OurGroceries |
| `templates/` | Pages (one per page, named like its address: `/tags` is `tags.html`) |
| `static/` | Styles, scripts and icons; `css/colors.css` is the one set of colors the web pages, printed recipes, recipe cards and cookbook PDF all use |
| `cookbook_layout/` | The printable cookbook's layout, styles and font |
| `database/` | The database tables and history triggers (`schema.sql`), and what a new recipe starts as (`new_recipe.json`) |
| `scripts/` | Programs run by hand: backups, password reset, building the cookbook on a PC, making the demo site |
| `docs/screenshots/` | The screenshots above, taken from the demo site |
| `windows/` | The Windows helper scripts above (never uploaded to the server) |
| `tests/` | The tests, one file per feature (`test_tags.py` tests the Tags page) |
| `pytest.ini`, `ruff.toml`, `.github/` | Test and lint settings, and the GitHub Actions workflow that runs both on every push |

Not in the project (created as you go, and kept out of git): `data/`
(the site's data folder), `demo_data/` (the demo site), `.venv/` (Python
packages) and, for the Windows
scripts, `local_data/` (a copy of the live site's data) and `tools/`
(`weasyprint.exe`).

## License

[MIT](LICENSE) - use it, change it, share it.
