-- Recipe site database.
--
-- Safe to run on an existing database: every statement only creates what
-- is missing and never removes or changes data. The site runs this file
-- itself each time it starts (helpers/db_setup.py), so a new install gets
-- its database automatically.


-- Table to hold Recipe information
CREATE TABLE IF NOT EXISTS recipe_tbl(
   recipe_id TEXT NOT NULL,
   recipe_json TEXT NOT NULL,
   PRIMARY KEY (recipe_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_recipe_id ON recipe_tbl (recipe_id);

CREATE TABLE IF NOT EXISTS recipe_history_tbl(
   recipe_id TEXT NOT NULL,
   recipe_json TEXT NOT NULL,
   updated DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_recipe_history_recipe_id ON recipe_history_tbl (recipe_id);

-- Keeps the old version of a recipe each time it's edited - but not when
-- only its category changed (an admin renaming or merging categories), so
-- that doesn't add a version to every recipe in the category. Edits on the
-- edit page always count, as they also change dateModified.
CREATE TRIGGER IF NOT EXISTS recipe_history_tbl_trigger
AFTER UPDATE ON recipe_tbl
FOR EACH ROW
WHEN CASE WHEN json_valid(OLD.recipe_json) AND json_valid(NEW.recipe_json)
          THEN json_remove(OLD.recipe_json, '$.recipeCategory') IS NOT json_remove(NEW.recipe_json, '$.recipeCategory')
          ELSE 1 END
BEGIN
    INSERT INTO recipe_history_tbl (recipe_id, recipe_json)
    VALUES (OLD.recipe_id, OLD.recipe_json);
END;

CREATE TRIGGER IF NOT EXISTS recipe_delete_trigger
AFTER DELETE ON recipe_tbl
FOR EACH ROW
BEGIN
    INSERT INTO recipe_history_tbl (recipe_id, recipe_json)
    VALUES (OLD.recipe_id, OLD.recipe_json);
END;

-- Table to hold Recipe Tag information
CREATE TABLE IF NOT EXISTS recipe_tags_tbl(
   recipe_id TEXT NOT NULL,
   tag_name TEXT NOT NULL,
   UNIQUE(recipe_id, tag_name),
   FOREIGN KEY (tag_name) REFERENCES tag_tbl(tag_name),
   FOREIGN KEY (recipe_id) REFERENCES recipe_tbl(recipe_id)
);
CREATE INDEX IF NOT EXISTS idx_unique_recipe_tags_recipe_id ON recipe_tags_tbl (recipe_id);

-- Table to hold Recipe Views information
CREATE TABLE IF NOT EXISTS recipe_views_tbl(
   recipe_id TEXT NOT NULL,
   recipe_views INTEGER,
   PRIMARY KEY (recipe_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_recipe_views_recipe_id ON recipe_views_tbl (recipe_id);

-- Tags, each with its badge color (a Bootstrap class, picked on the Tags page) --
CREATE TABLE IF NOT EXISTS tag_tbl(
   tag_name TEXT NOT NULL,
   tag_color TEXT NOT NULL DEFAULT 'badge-secondary',
   PRIMARY KEY (tag_name)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_tag_name ON tag_tbl (tag_name);

-- Users. user_role is one of the roles in config.USER_ROLES (the code
-- decides what each role may do). --
CREATE TABLE IF NOT EXISTS users(
   user_email TEXT NOT NULL,
   user_name TEXT NOT NULL,
   user_role TEXT NOT NULL,
   user_password TEXT NOT NULL,
   user_active INTEGER,
   PRIMARY KEY (user_email)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_user_email ON users (user_email);

-- Each person's link to OurGroceries (helpers/grocery_links.py): the
-- sign-in cookie and team id OurGroceries gave back, never the password,
-- and the shopping list ticked ingredients go to. --
CREATE TABLE IF NOT EXISTS grocery_link_tbl(
   user_email TEXT NOT NULL PRIMARY KEY,
   og_email TEXT NOT NULL,
   auth TEXT NOT NULL,
   team_id TEXT NOT NULL,
   list_id TEXT,
   list_name TEXT,
   linked_at TEXT NOT NULL
);

-- Failed logins, used to pause an account after repeated wrong passwords --
CREATE TABLE IF NOT EXISTS login_failures(
   user_email TEXT NOT NULL,
   failed_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_failures_email ON login_failures (user_email);

-- Comments on recipes (tweaks, family notes). Kept when a recipe is deleted. --
CREATE TABLE IF NOT EXISTS recipe_comments_tbl(
   comment_id INTEGER PRIMARY KEY AUTOINCREMENT,
   recipe_id TEXT NOT NULL,
   user_email TEXT NOT NULL,
   comment TEXT NOT NULL,
   created_at TEXT NOT NULL,
   edited_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_recipe_comments_recipe_id ON recipe_comments_tbl (recipe_id);

-- Pictures of the original recipe (a photo or scan of the handwritten card).
-- The picture itself is a file in config.RECIPE_IMAGE_DIR; file_name is its
-- name there. Kept when a recipe is deleted, so a restore brings them back. --
CREATE TABLE IF NOT EXISTS recipe_images_tbl(
   image_id INTEGER PRIMARY KEY AUTOINCREMENT,
   recipe_id TEXT NOT NULL,
   file_name TEXT NOT NULL UNIQUE,
   uploaded_by TEXT NOT NULL,
   uploaded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_recipe_images_recipe_id ON recipe_images_tbl (recipe_id);

-- Site settings changed on the Site Settings page (site name, welcome
-- line): one row each, the value as JSON. Starting values are added
-- by the app (helpers/site_settings.py). --
CREATE TABLE IF NOT EXISTS site_settings_tbl(
   name TEXT NOT NULL PRIMARY KEY,
   value TEXT NOT NULL
);

-- Recipe categories, in the order they appear in the Recipes menu and the
-- cookbook. Each recipe stores its category's name (recipeCategory in its
-- JSON). The starting list is added by the app (helpers/categories.py). --
CREATE TABLE IF NOT EXISTS recipe_category_tbl(
   category_name TEXT NOT NULL PRIMARY KEY COLLATE NOCASE,
   position INTEGER NOT NULL
);

-- Nutrition estimate fixes made on a recipe's nutrition page, for every
-- recipe (helpers/nutrition.py). They go on top of the recipe-nutrition
-- package's own table. A food for an ingredient name ("flour" -> FDC ID):
CREATE TABLE IF NOT EXISTS nutrition_food_tbl(
   name TEXT NOT NULL PRIMARY KEY,
   fdc_id INTEGER NOT NULL,
   changed_by TEXT,
   changed_at TEXT
);
-- ...and grams in one unit of a food ("can", "count" = one item):
CREATE TABLE IF NOT EXISTS nutrition_size_tbl(
   fdc_id INTEGER NOT NULL,
   unit TEXT NOT NULL,
   grams REAL NOT NULL,
   changed_by TEXT,
   changed_at TEXT,
   PRIMARY KEY (fdc_id, unit)
);
-- ...and a food typed in from its nutrition label, for an ingredient name
-- USDA has no good match for. Values are the label's, per serving; blank
-- ones are NULL ("not on the label"):
CREATE TABLE IF NOT EXISTS nutrition_label_tbl(
   name TEXT NOT NULL PRIMARY KEY,
   food_name TEXT NOT NULL,
   serving_grams REAL NOT NULL,
   serving TEXT,
   calories REAL NOT NULL,
   fat_g REAL,
   saturated_fat_g REAL,
   carbs_g REAL,
   fiber_g REAL,
   sugars_g REAL,
   protein_g REAL,
   sodium_mg REAL,
   cholesterol_mg REAL,
   changed_by TEXT,
   changed_at TEXT
);
