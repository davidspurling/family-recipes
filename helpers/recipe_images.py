"""
Pictures of the original recipe: a photo or scan of the handwritten card or
cookbook page, shown on the recipe page.

Each picture is a JPEG file in the image folder (config.RECIPE_IMAGE_DIR),
named with a random id, plus a row in recipe_images_tbl saying which recipe
it belongs to. Like comments, pictures aren't part of the recipe itself, so
adding one doesn't need a new recipe version, and they're kept when a recipe
is deleted so a restore brings them back.

Every upload is opened and saved again by Pillow (prepare), which:
  - refuses anything that isn't really a picture
  - turns it the right way up (phones store a "rotate me" note instead)
  - shrinks it to a sensible size for a web page
  - leaves out everything else the file carried, such as where the photo
    was taken (phones record the GPS position)
"""
import io
import logging
import os
import uuid
from datetime import datetime

from PIL import Image, ImageOps, UnidentifiedImageError

log = logging.getLogger(__name__)

JPEG_QUALITY = 85


class ImageProblem(Exception):
    """The upload can't be used; the message says why, for the person uploading."""


# ---------------------------------------------------------------- the picture itself
def prepare(stream, long_edge):
    """The uploaded file (a file object) as JPEG bytes: upright, no longer
    than long_edge pixels on its longest side, without any other data the
    file carried. Raises ImageProblem if it isn't a picture Pillow can read."""
    try:
        with Image.open(stream) as picture:
            picture.load()
            upright = ImageOps.exif_transpose(picture)
        upright.thumbnail((long_edge, long_edge))
        flat = _on_white(upright)
    except Image.DecompressionBombError:
        raise ImageProblem("That picture is too large to use - try a smaller photo or scan") from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise ImageProblem("That file isn't a picture the site can read - use a JPEG or PNG photo or scan") from None

    out = io.BytesIO()
    flat.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)
    return out.getvalue()


def _on_white(picture):
    """The picture in plain RGB, with any see-through parts made white
    (a JPEG can't be see-through)."""
    if picture.mode in ("RGBA", "LA", "P"):
        with_alpha = picture.convert("RGBA")
        flat = Image.new("RGB", with_alpha.size, "white")
        flat.paste(with_alpha, mask=with_alpha.getchannel("A"))
        return flat
    # A fresh copy holding only the pixels, none of the file's other data
    return Image.frombytes("RGB", picture.size, picture.convert("RGB").tobytes())


# ---------------------------------------------------------------- the database and the folder
def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def add(con, folder, recipe_id, user_email, jpeg):
    """Save a picture (JPEG bytes from prepare) for the recipe. Its id."""
    os.makedirs(folder, exist_ok=True)
    file_name = uuid.uuid4().hex + ".jpg"
    path = os.path.join(folder, file_name)
    temp = path + ".new"
    with open(temp, "wb") as f:
        f.write(jpeg)
    os.replace(temp, path)
    try:
        with con:
            cursor = con.execute(
               "INSERT INTO recipe_images_tbl (recipe_id, file_name, uploaded_by, uploaded_at) "
               "VALUES (?, ?, ?, ?)", (recipe_id, file_name, user_email, _now()))
    except Exception:
        os.remove(path)          # don't leave a file nothing points to
        raise
    return cursor.lastrowid


def for_recipe(con, recipe_id):
    """The recipe's pictures, oldest first: [{"id", "uploaded_by", "uploaded_at"}]"""
    rows = con.execute(
       "SELECT image_id, uploaded_by, uploaded_at FROM recipe_images_tbl "
       "WHERE recipe_id = ? ORDER BY image_id", [recipe_id]).fetchall()
    return [{"id": r[0], "uploaded_by": r[1], "uploaded_at": r[2]} for r in rows]


def get(con, image_id):
    """{"id", "recipe_id", "file_name"}, or None if there's no such picture."""
    row = con.execute("SELECT image_id, recipe_id, file_name FROM recipe_images_tbl WHERE image_id = ?",
                      [image_id]).fetchone()
    if row is None:
        return None
    return {"id": row[0], "recipe_id": row[1], "file_name": row[2]}


def remove(con, folder, image_id):
    """Delete a picture: its row, then its file."""
    image = get(con, image_id)
    if image is None:
        return
    with con:
        con.execute("DELETE FROM recipe_images_tbl WHERE image_id = ?", [image_id])
    path = os.path.join(folder, image["file_name"])
    try:
        os.remove(path)
    except FileNotFoundError:
        log.warning(f"Recipe picture {path} was already gone")


def all_images(con):
    """Every picture of a recipe that isn't deleted, in upload order:
    [(recipe_id, file_name)]"""
    return con.execute(
       "SELECT recipe_id, file_name FROM recipe_images_tbl "
       "WHERE recipe_id IN (SELECT recipe_id FROM recipe_tbl) ORDER BY image_id").fetchall()
