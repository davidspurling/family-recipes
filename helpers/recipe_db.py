"""
Recipes, their tags, view counts and comments in the database.

Errors aren't caught here: if the database can't do something (locked,
disk full), the page fails and the error is logged, instead of the site
carrying on as if it had worked.
"""
import json
from datetime import datetime

# The columns every recipe list shows: id, name, category, author
_LIST_COLUMNS = ("recipe_id, json_extract(recipe_json, '$.name'), json_extract(recipe_json, '$.recipeCategory'), "
                 "json_extract(recipe_json, '$.author')")


class RecipeDB:

    def __init__(self, connection):
        """connection: an open database connection (the caller closes it)."""
        self.connection = connection

    # ------------------------------------------------------------ recipes
    def upsert_recipe(self, recipe_id, recipe_json):
        """Save a recipe (recipe_json is the JSON text), adding it if it's new."""
        with self.connection:
            updated = self.connection.execute("UPDATE recipe_tbl SET recipe_json = ? WHERE recipe_id = ?",
                                              (recipe_json, recipe_id)).rowcount
            if not updated:
                self.connection.execute("INSERT INTO recipe_tbl (recipe_id, recipe_json) VALUES (?, ?)",
                                        (recipe_id, recipe_json))

    def get_recipe_by_id(self, recipe_id):
        """The recipe as a dict, or None if there's no such recipe."""
        row = self.connection.execute("SELECT recipe_json FROM recipe_tbl WHERE recipe_id = ?",
                                      [recipe_id]).fetchone()
        return json.loads(row[0]) if row else None

    def get_all_recipes(self):
        """Every recipe: [(recipe_id, recipe as a dict)]"""
        rows = self.connection.execute("SELECT recipe_id, recipe_json FROM recipe_tbl").fetchall()
        return [(recipe_id, json.loads(text)) for recipe_id, text in rows]

    def get_recipe_history(self, recipe_id):
        """Old versions of a recipe, oldest first: [(recipe_json, archived_at)].
        archived_at is when that version was replaced (UTC)."""
        return self.connection.execute(
           "SELECT recipe_json, updated FROM recipe_history_tbl "
           "WHERE recipe_id = ? ORDER BY rowid", [recipe_id]).fetchall()

    def delete_recipe(self, recipe_id):
        """Delete a recipe and its tags (the delete trigger keeps its last
        version, so it can be restored)."""
        with self.connection:
            self.connection.execute("DELETE FROM recipe_tbl WHERE recipe_id = ?", [recipe_id])
            self.connection.execute("DELETE FROM recipe_tags_tbl WHERE recipe_id = ?", [recipe_id])

    # ------------------------------------------------------------ recipe lists
    # Each returns [(recipe_id, name, category, author)]

    def get_recipes_in_category(self, category):
        return self.connection.execute(
           f"SELECT {_LIST_COLUMNS} FROM recipe_tbl "
           "WHERE json_extract(recipe_json, '$.recipeCategory') = ? COLLATE NOCASE "
           "ORDER BY json_extract(recipe_json, '$.name')", [category]).fetchall()

    def get_recipes_by_tag(self, tag_name):
        return self.connection.execute(
           f"SELECT {_LIST_COLUMNS} FROM recipe_tbl "
           "WHERE recipe_id IN (SELECT recipe_id FROM recipe_tags_tbl WHERE tag_name = ?) "
           "ORDER BY json_extract(recipe_json, '$.recipeCategory'), json_extract(recipe_json, '$.name')",
           [tag_name]).fetchall()

    def get_recent_recipes(self, limit=5):
        """The most recently added recipes."""
        return self.connection.execute(
           f"SELECT {_LIST_COLUMNS} FROM recipe_tbl "
           "ORDER BY json_extract(recipe_json, '$.dateCreated') DESC LIMIT ?", [limit]).fetchall()

    def get_most_viewed_recipes(self, limit=5):
        return self.connection.execute(
           f"SELECT {_LIST_COLUMNS} FROM recipe_tbl "
           "JOIN recipe_views_tbl USING (recipe_id) "
           "ORDER BY recipe_views DESC LIMIT ?", [limit]).fetchall()

    def search_recipes(self, search_term):
        """Recipes with the words in their name, ingredients or instructions."""
        like = f"%{search_term}%"
        return self.connection.execute(
           f"SELECT {_LIST_COLUMNS} FROM recipe_tbl "
           "WHERE json_extract(recipe_json, '$.recipeIngredient') LIKE ? "
           "OR json_extract(recipe_json, '$.recipeInstruction') LIKE ? "
           "OR json_extract(recipe_json, '$.name') LIKE ? "
           "ORDER BY json_extract(recipe_json, '$.recipeCategory'), json_extract(recipe_json, '$.name')",
           (like, like, like)).fetchall()

    def increment_recipe_view_count(self, recipe_id):
        with self.connection:
            updated = self.connection.execute(
               "UPDATE recipe_views_tbl SET recipe_views = recipe_views + 1 WHERE recipe_id = ?", [recipe_id]).rowcount
            if not updated:
                self.connection.execute("INSERT INTO recipe_views_tbl (recipe_id, recipe_views) VALUES (?, 1)",
                                        [recipe_id])

    # ------------------------------------------------------------ tags
    def get_tags(self):
        """Every tag: [(name, color)]"""
        return self.connection.execute("SELECT tag_name, tag_color FROM tag_tbl ORDER BY tag_name").fetchall()

    def get_recipe_tags(self, recipe_id):
        """The recipe's tags: [(name, color)]"""
        return self.connection.execute(
           "SELECT t.tag_name, t.tag_color FROM tag_tbl t "
           "JOIN recipe_tags_tbl rt ON t.tag_name = rt.tag_name "
           "WHERE rt.recipe_id = ? ORDER BY t.tag_name", [recipe_id]).fetchall()

    def get_all_recipe_tags(self):
        """Every recipe's tag names: {recipe_id: [name, ...]}"""
        tags = {}
        rows = self.connection.execute("SELECT recipe_id, tag_name FROM recipe_tags_tbl ORDER BY tag_name")
        for recipe_id, tag_name in rows:
            tags.setdefault(recipe_id, []).append(tag_name)
        return tags

    def get_available_tags(self, recipe_id):
        """The tags the recipe doesn't have yet: [(name, color)]"""
        return self.connection.execute(
           "SELECT tag_name, tag_color FROM tag_tbl "
           "WHERE tag_name NOT IN (SELECT tag_name FROM recipe_tags_tbl WHERE recipe_id = ?) "
           "ORDER BY tag_name", [recipe_id]).fetchall()

    def update_recipe_tags(self, recipe_id, tag_list):
        """Give the recipe exactly these tags (all or nothing)."""
        with self.connection:
            self.connection.execute("DELETE FROM recipe_tags_tbl WHERE recipe_id = ?", [recipe_id])
            self.connection.executemany("INSERT OR IGNORE INTO recipe_tags_tbl (tag_name, recipe_id) VALUES (?, ?)",
                                        [(tag_name, recipe_id) for tag_name in tag_list])

    def delete_tag(self, tag_name):
        """Delete a tag, taking it off every recipe."""
        with self.connection:
            self.connection.execute("DELETE FROM tag_tbl WHERE tag_name = ?", [tag_name])
            self.connection.execute("DELETE FROM recipe_tags_tbl WHERE tag_name = ?", [tag_name])

    # ------------------------------------------------------------ comments
    # Comments (tweaks, family notes on a recipe) are kept in their own table,
    # not in the recipe, so commenting doesn't need edit rights or create
    # recipe history. They stay when a recipe is deleted, so a restore brings
    # them back.

    @staticmethod
    def _now():
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def get_comments(self, recipe_id):
        """Oldest first, like a conversation, with each writer's name."""
        rows = self.connection.execute("""
           SELECT c.comment_id, c.user_email, COALESCE(u.user_name, c.user_email),
                  c.comment, c.created_at, c.edited_at
           FROM recipe_comments_tbl c
           LEFT JOIN users u ON u.user_email = c.user_email COLLATE NOCASE
           WHERE c.recipe_id = ?
           ORDER BY c.comment_id""", [recipe_id]).fetchall()
        return [{"id": r[0], "email": r[1], "name": r[2], "text": r[3],
                 "created_at": r[4], "edited_at": r[5]} for r in rows]

    def get_comment(self, comment_id):
        r = self.connection.execute(
           "SELECT comment_id, recipe_id, user_email, comment FROM recipe_comments_tbl "
           "WHERE comment_id = ?", [comment_id]).fetchone()
        return {"id": r[0], "recipe_id": r[1], "email": r[2], "text": r[3]} if r else None

    def add_comment(self, recipe_id, user_email, text):
        with self.connection:
            cursor = self.connection.execute(
               "INSERT INTO recipe_comments_tbl (recipe_id, user_email, comment, created_at) "
               "VALUES (?, ?, ?, ?)", (recipe_id, user_email, text, self._now()))
        return cursor.lastrowid

    def update_comment(self, comment_id, text):
        with self.connection:
            self.connection.execute(
               "UPDATE recipe_comments_tbl SET comment = ?, edited_at = ? WHERE comment_id = ?",
               (text, self._now(), comment_id))

    def delete_comment(self, comment_id):
        with self.connection:
            self.connection.execute("DELETE FROM recipe_comments_tbl WHERE comment_id = ?", [comment_id])

    def comment_counts(self, recipe_ids):
        if not recipe_ids:
            return {}
        marks = ",".join("?" * len(recipe_ids))
        return dict(self.connection.execute(
           f"SELECT recipe_id, COUNT(*) FROM recipe_comments_tbl WHERE recipe_id IN ({marks}) GROUP BY recipe_id",
           list(recipe_ids)).fetchall())

    # ------------------------------------------------------------ recently deleted
    # Deleting a recipe removes it from recipe_tbl, but the delete trigger
    # keeps its last version in recipe_history_tbl. Those are the deleted
    # recipes; restoring puts that version back.
    _LAST_DELETED_VERSIONS = """
       SELECT h.recipe_id, h.recipe_json, h.updated
       FROM recipe_history_tbl h
       JOIN (SELECT recipe_id, MAX(rowid) AS last_row FROM recipe_history_tbl
             WHERE recipe_id NOT IN (SELECT recipe_id FROM recipe_tbl)
             GROUP BY recipe_id) d
         ON h.rowid = d.last_row"""

    def get_deleted_recipes(self):
        """Newest deletion first: [(recipe_id, recipe_dict, deleted_at_utc)]"""
        rows = self.connection.execute(self._LAST_DELETED_VERSIONS + " ORDER BY h.rowid DESC").fetchall()
        return [(rid, json.loads(text), deleted_at) for rid, text, deleted_at in rows]

    def get_deleted_recipe(self, recipe_id):
        row = self.connection.execute(self._LAST_DELETED_VERSIONS + " WHERE h.recipe_id = ?",
                                      [recipe_id]).fetchone()
        return (json.loads(row[1]), row[2]) if row else None

    def restore_recipe(self, recipe_id):
        """Put a deleted recipe back as it was. False if it isn't deleted."""
        deleted = self.get_deleted_recipe(recipe_id)
        if deleted is None:
            return False
        with self.connection:
            self.connection.execute("INSERT INTO recipe_tbl (recipe_id, recipe_json) VALUES (?, ?)",
                                    (recipe_id, json.dumps(deleted[0])))
        return True
