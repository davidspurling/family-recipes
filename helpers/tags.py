"""
Tags: each has its own badge color, picked on the Tags page (Admin menu).

Each function takes an open database connection (con).
"""
NAME_MAX = 30
DEFAULT_COLOR = "badge-secondary"


# ---------------------------------------------------------------- reading
def all_tags(con):
    """[(name, color, number of recipes)] in name order."""
    return con.execute("SELECT t.tag_name, t.tag_color, COUNT(rt.recipe_id) FROM tag_tbl t "
                       "LEFT JOIN recipe_tags_tbl rt ON rt.tag_name = t.tag_name "
                       "GROUP BY t.tag_name ORDER BY t.tag_name").fetchall()


def find(con, name):
    """The tag's name as stored, ignoring capitals (None if there's no such tag)."""
    row = con.execute("SELECT tag_name FROM tag_tbl WHERE tag_name = ? COLLATE NOCASE", (name,)).fetchone()
    if row is None:
        return None
    return row[0]


# ---------------------------------------------------------------- changing
def add(con, name, color):
    with con:
        con.execute("INSERT INTO tag_tbl (tag_name, tag_color) VALUES (?, ?)", (name, color))


def set_color(con, name, color):
    with con:
        con.execute("UPDATE tag_tbl SET tag_color = ? WHERE tag_name = ?", (color, name))
