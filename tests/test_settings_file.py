"""
Settings: defaults, settings.toml in the data folder, environment
variables on top, and the secret key made on first run.
"""
import importlib
import os

import pytest

import config


@pytest.fixture
def load(monkeypatch, tmp_path):
    """Reload config with a fresh, empty data folder and no RECIPE_* variables."""
    for var in ["RECIPE_DB", "RECIPE_LOG_DIR", "RECIPE_SECRET_KEY_FILE", "RECIPE_SETTINGS",
                "RECIPE_HTTPS", "SECRET_KEY"]:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("RECIPE_DATA_DIR", str(tmp_path))

    def reload(settings=None):
        if settings is not None:
            (tmp_path / "settings.toml").write_text(settings, encoding="utf-8")
        return importlib.reload(config)

    yield reload
    monkeypatch.undo()
    importlib.reload(config)   # back to the test session's settings


# ------------------------------------------------------------ defaults and data folder
def test_defaults_put_everything_in_the_data_folder(load, tmp_path):
    c = load()
    assert c.HTTPS is False
    assert c.DB_PATH == str(tmp_path / "recipe.db")
    assert c.LOG_DIR == str(tmp_path / "logs")
    assert c.SECRET_KEY_FILE == str(tmp_path / "secret_key")


def test_starting_values_for_a_new_database(load):
    c = load()
    assert c.STARTING_SITE_NAME == "Family Recipes"
    assert c.STARTING_CATEGORIES[0] == "Appetizers" and len(c.STARTING_CATEGORIES) == 13


# ------------------------------------------------------------ settings.toml
def test_settings_file_overrides_defaults(load):
    assert load("https = true\n").HTTPS is True


def test_example_settings_file_is_valid_and_matches_defaults(load):
    with open(os.path.join(config.BASE_DIR, "settings.example.toml"), encoding="utf-8") as f:
        c = load(f.read())
    assert c.HTTPS == c.DEFAULTS["https"]


@pytest.mark.parametrize("bad, message", [
    ("https = tru\n", "isn't valid"),
    ('color = "red"\n', "unknown setting"),
    ('site_name = "Ours"\n', "unknown setting"),      # now on the Site Settings page
    ('https = "yes"\n', "https must be true or false"),
])
def test_bad_settings_give_a_clear_error(load, bad, message):
    with pytest.raises(RuntimeError, match=message):
        load(bad)


# ------------------------------------------------------------ environment variables
def test_environment_overrides_settings_file(load, monkeypatch, tmp_path):
    monkeypatch.setenv("RECIPE_HTTPS", "1")
    monkeypatch.setenv("RECIPE_DB", "/srv/recipes.db")
    monkeypatch.setenv("RECIPE_LOG_DIR", "/var/log/recipes")
    c = load("https = false\n")
    assert c.HTTPS is True
    assert c.DB_PATH == "/srv/recipes.db"
    assert c.ACTIVITY_LOG == os.path.join("/var/log/recipes", "recipe_activity.log")


def test_settings_file_location_can_be_moved(load, monkeypatch, tmp_path):
    elsewhere = tmp_path / "elsewhere.toml"
    elsewhere.write_text("https = true\n", encoding="utf-8")
    monkeypatch.setenv("RECIPE_SETTINGS", str(elsewhere))
    assert load().HTTPS is True


# ------------------------------------------------------------ secret key
def test_secret_key_created_on_first_run_and_kept(load, tmp_path):
    first = load().SECRET_KEY
    assert len(first) == 64
    assert (tmp_path / "secret_key").read_text().strip() == first
    assert load().SECRET_KEY == first          # same key after a restart


def test_secret_key_file_can_live_elsewhere(load, monkeypatch, tmp_path):
    key_file = tmp_path / "private" / "key"
    key_file.parent.mkdir()
    key_file.write_text("existing-key\n")
    monkeypatch.setenv("RECIPE_SECRET_KEY_FILE", str(key_file))
    assert load().SECRET_KEY == "existing-key"


def test_secret_key_from_environment_wins(load, monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "from-env")
    assert load().SECRET_KEY == "from-env"
    assert not (tmp_path / "secret_key").exists()


def test_unwritable_key_location_gives_a_clear_error(load, monkeypatch, tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("")
    monkeypatch.setenv("RECIPE_SECRET_KEY_FILE", str(blocker / "secret_key"))
    with pytest.raises(RuntimeError, match="Can't create the secret key file"):
        load()


def test_no_secret_key_in_the_code():
    with open(config.__file__, encoding="utf-8") as f:
        code = f.read()
    assert "5FCCBE43C499A37B1A1A437B2285C" not in code
    assert "local-development-only" not in code
