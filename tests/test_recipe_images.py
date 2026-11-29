"""
Pictures of the original recipe (a photo or scan of the handwritten card):
added and removed on the edit page and saved with the recipe, shown to
everyone on the recipe page, and cleaned up on the way in.
"""
import html
import io
import os
import zipfile

import pytest
from PIL import Image

import app as app_module
import config
from conftest import ADMIN, ALICE, BOB, CAKE, SOUP, flashes, get_recipe, login_as
from helpers import export, recipe_images

ORIENTATION = 0x0112
GPS_INFO = 0x8825
MAKE = 0x010F

CAKE_FORM = {"uuid": CAKE, "category": "Desserts", "recipe_name": "Chocolate Cake",
             "ingred[]": ["2 cups flour", "1 cup cocoa powder"],
             "directions[]": ["Mix everything.", "Bake for 30 minutes."]}
SOUP_FORM = {"uuid": SOUP, "category": "Soups", "recipe_name": "Chicken Soup",
             "ingred[]": ["1 whole chicken", "2 carrots"],
             "directions[]": ["Simmer gently for two hours."]}


def picture(size=(400, 300), color="tan", file_format="JPEG", exif=None, mode="RGB"):
    """A made-up picture file, as bytes."""
    out = io.BytesIO()
    image = Image.new(mode, size, color)
    if exif is None:
        image.save(out, file_format)
    else:
        image.save(out, file_format, exif=exif)
    return out.getvalue()


def phone_photo_exif(orientation=1):
    """EXIF like a phone writes: the camera, a rotate-me note, where it was taken."""
    exif = Image.Exif()
    exif[MAKE] = "Example Phone"
    exif[ORIENTATION] = orientation
    gps = exif.get_ifd(GPS_INFO)
    gps[1] = "N"
    gps[2] = (40.0, 26.0, 46.0)
    return exif


def save(client, form=CAKE_FORM, pictures=(), remove=(), **changes):
    """Save the edit page, with these picture files (bytes, or (bytes, file name))
    and these picture ids ticked Remove."""
    data = dict(form)
    data.update(changes)
    files = []
    for item in pictures:
        if isinstance(item, tuple):
            files.append((io.BytesIO(item[0]), item[1]))
        else:
            files.append((io.BytesIO(item), "card.jpg"))
    if files:
        data["image"] = files
    if remove:
        data["remove_image"] = [str(image_id) for image_id in remove]
    return client.post("/save_recipe", data=data, content_type="multipart/form-data")


def stored(db):
    """[(image_id, recipe_id, file_name, uploaded_by)] in the database."""
    return db.execute("SELECT image_id, recipe_id, file_name, uploaded_by FROM recipe_images_tbl "
                      "ORDER BY image_id").fetchall()


def stored_picture(db):
    """The one stored picture, opened."""
    (_, _, file_name, _), = stored(db)
    return Image.open(os.path.join(config.RECIPE_IMAGE_DIR, file_name))


def history_rows(db):
    return db.execute("SELECT COUNT(*) FROM recipe_history_tbl").fetchone()[0]


def page_text(client, url):
    return html.unescape(client.get(url).data.decode())


def page(client, recipe_id=CAKE):
    return page_text(client, f"/view_recipe?recipe_id={recipe_id}")


def editor(client, recipe_id=CAKE):
    return page_text(client, f"/edit_recipe?recipe_id={recipe_id}")


# ================================================================ adding, on the edit page
def test_author_adds_a_picture_when_saving(client, db):
    login_as(client, ALICE)
    response = save(client, pictures=[picture()])
    assert response.status_code == 302
    assert response.location.endswith(f"/view_recipe?recipe_id={CAKE}")
    (image_id, recipe_id, file_name, uploaded_by), = stored(db)
    assert recipe_id == CAKE and uploaded_by == ALICE
    assert os.path.isfile(os.path.join(config.RECIPE_IMAGE_DIR, file_name))
    assert f'src="/recipe_image/{image_id}"' in page(client)


def test_several_pictures_in_one_save(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture(), picture(color="white")])
    assert len(stored(db)) == 2


def test_a_new_recipe_saved_with_its_picture(client, db):
    login_as(client, BOB)
    new_id = "recipe-new-pie"
    save(client, form=dict(CAKE_FORM, uuid=new_id, recipe_name="Apple Pie"), pictures=[picture()])
    assert get_recipe(db, new_id)["name"] == "Apple Pie"
    (_, recipe_id, _, uploaded_by), = stored(db)
    assert recipe_id == new_id and uploaded_by == BOB


def test_admin_adds_a_picture_to_anyones_recipe(client, db):
    login_as(client, ADMIN)
    save(client, pictures=[picture()])
    assert len(stored(db)) == 1


def test_others_cannot_add_a_picture(client, db):
    login_as(client, BOB)
    save(client, pictures=[picture()])              # Alice's cake
    assert flashes(client) == ["Must be author or admin to edit recipe"]
    assert stored(db) == []


def test_logged_out_cannot_add_a_picture(client, db):
    response = save(client, pictures=[picture()])
    assert response.status_code == 302 and "/login" in response.location
    assert stored(db) == []


def test_saving_without_a_picture_adds_none(client, db):
    login_as(client, ALICE)
    save(client, recipe_name="Chocolate Fudge Cake")
    assert stored(db) == []
    assert get_recipe(db, CAKE)["name"] == "Chocolate Fudge Cake"


def test_a_picture_alone_is_not_a_new_recipe_version(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    assert history_rows(db) == 0
    assert get_recipe(db, CAKE)["dateModified"] == ""        # as it was


def test_text_and_picture_together_make_one_version(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture()], recipe_name="Chocolate Fudge Cake")
    assert history_rows(db) == 1
    assert len(stored(db)) == 1


def test_a_file_that_is_not_a_picture_saves_nothing(client, db):
    login_as(client, ALICE)
    response = save(client, pictures=[(b"<html>not a picture</html>", "card.jpg")], recipe_name="Renamed Cake")
    assert response.status_code == 200                       # the editor again, with what was typed
    text = html.unescape(response.data.decode())
    assert "card.jpg: That file isn't a picture the site can read" in text
    assert "Nothing was saved" in text
    assert '"Renamed Cake"' in text
    assert get_recipe(db, CAKE)["name"] == "Chocolate Cake"
    assert stored(db) == []
    assert not os.path.exists(config.RECIPE_IMAGE_DIR) or os.listdir(config.RECIPE_IMAGE_DIR) == []


def test_one_bad_picture_stops_the_good_ones_too(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture(), (picture()[:200], "broken.jpg")])
    assert stored(db) == []


def test_too_many_pictures_saves_nothing(client, db, monkeypatch):
    monkeypatch.setattr(config, "MAX_IMAGES_PER_RECIPE", 2)
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    response = save(client, pictures=[picture(), picture()], recipe_name="Renamed Cake")
    assert "A recipe can have up to 2 pictures" in html.unescape(response.data.decode())
    assert len(stored(db)) == 1
    assert get_recipe(db, CAKE)["name"] == "Chocolate Cake"


def test_removing_one_makes_room_for_another_in_the_same_save(client, db, monkeypatch):
    monkeypatch.setattr(config, "MAX_IMAGES_PER_RECIPE", 1)
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    (old_id, _, _, _), = stored(db)
    save(client, pictures=[picture(color="white")], remove=[old_id])
    (new_id, _, _, _), = stored(db)
    assert new_id != old_id


def test_pictures_too_big_are_refused_with_a_message(client, db, monkeypatch):
    monkeypatch.setitem(app_module.app.config, "MAX_CONTENT_LENGTH", 10_000)
    login_as(client, ALICE)
    response = client.post("/save_recipe",
                           data=dict(CAKE_FORM, image=(io.BytesIO(b"x" * 20_000), "big.jpg")),
                           content_type="multipart/form-data",
                           headers={"Referer": f"http://localhost/edit_recipe?recipe_id={CAKE}"})
    assert response.status_code == 302
    assert response.location.endswith(f"/edit_recipe?recipe_id={CAKE}")
    assert flashes(client) == [f"The pictures were too big - up to {config.MAX_UPLOAD_MB} MB in all. "
                               "Nothing was saved."]
    assert stored(db) == []


def test_adding_is_logged(client, caplog):
    caplog.set_level("INFO", logger="recipe_activity")
    login_as(client, ALICE)
    save(client, pictures=[picture(), picture()])
    assert any(r.getMessage() == f'PICTURE  "Chocolate Cake" ({CAKE}) by {ALICE} - added 2' for r in caplog.records)


def test_the_old_separate_upload_addresses_are_gone(client):
    login_as(client, ALICE)
    assert client.post("/add_recipe_image", data={"recipe_id": CAKE}).status_code == 404
    assert client.post("/delete_recipe_image", data={"image_id": "1"}).status_code == 404


# ================================================================ removing, on the edit page
def test_author_removes_a_picture(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    (image_id, _, file_name, _), = stored(db)
    save(client, remove=[image_id])
    assert stored(db) == []
    assert not os.path.exists(os.path.join(config.RECIPE_IMAGE_DIR, file_name))
    assert client.get(f"/recipe_image/{image_id}").status_code == 404
    assert history_rows(db) == 0


def test_admin_removes_anyones_picture(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    (image_id, _, _, _), = stored(db)
    login_as(client, ADMIN)
    save(client, remove=[image_id])
    assert stored(db) == []


def test_others_cannot_remove_a_picture(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    (image_id, _, _, _), = stored(db)
    login_as(client, BOB)
    save(client, remove=[image_id])
    assert len(stored(db)) == 1


def test_a_recipes_form_cannot_remove_another_recipes_picture(client, db):
    login_as(client, BOB)
    save(client, form=SOUP_FORM, pictures=[picture()])
    (soup_picture, _, _, _), = stored(db)
    login_as(client, ALICE)
    save(client, remove=[soup_picture, "abc"])       # Alice's cake form, naming Bob's soup picture
    assert len(stored(db)) == 1


def test_removing_is_logged(client, db, caplog):
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    (image_id, _, _, _), = stored(db)
    caplog.set_level("INFO", logger="recipe_activity")
    save(client, remove=[image_id])
    assert any(r.getMessage() == f'PICTURE  "Chocolate Cake" ({CAKE}) by {ALICE} - removed 1' for r in caplog.records)


# ================================================================ the edit page
def test_editor_offers_a_picture_upload(client):
    login_as(client, ALICE)
    text = editor(client)
    assert 'enctype="multipart/form-data"' in text
    assert 'type="file" id="image" name="image"' in text


def test_editor_for_a_new_recipe_offers_it_too(client):
    login_as(client, ALICE)
    assert 'name="image"' in editor(client, "new")


def test_editor_shows_the_pictures_with_remove_boxes(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    (image_id, _, _, _), = stored(db)
    text = editor(client)
    assert f'src="/recipe_image/{image_id}"' in text
    assert f'name="remove_image" value="{image_id}"' in text


def test_editor_says_when_a_recipe_has_the_most_pictures(client, monkeypatch):
    monkeypatch.setattr(config, "MAX_IMAGES_PER_RECIPE", 1)
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    text = editor(client)
    assert "the most it can have" in text
    assert 'name="image"' not in text


# ================================================================ how a picture is stored
def test_saved_as_a_jpeg_no_bigger_than_the_long_edge(client, db, monkeypatch):
    monkeypatch.setattr(config, "IMAGE_LONG_EDGE", 100)
    login_as(client, ALICE)
    save(client, pictures=[picture(size=(400, 200))])
    saved = stored_picture(db)
    assert saved.format == "JPEG"
    assert saved.size == (100, 50)


def test_a_small_picture_is_not_enlarged(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture(size=(120, 80))])
    assert stored_picture(db).size == (120, 80)


def test_turned_the_right_way_up(client, db):
    # A phone held upright saves a sideways picture plus "rotate 90°" (6)
    login_as(client, ALICE)
    save(client, pictures=[picture(size=(300, 100), exif=phone_photo_exif(orientation=6))])
    assert stored_picture(db).size == (100, 300)


def test_phone_data_and_location_are_left_out(client, db):
    login_as(client, ALICE)
    original = picture(exif=phone_photo_exif())
    assert Image.open(io.BytesIO(original)).getexif().get_ifd(GPS_INFO)     # the test picture has a location
    save(client, pictures=[original])
    saved = stored_picture(db)
    assert len(saved.getexif()) == 0
    assert "exif" not in saved.info


def test_a_png_is_saved_as_a_jpeg_on_white(client, db):
    login_as(client, ALICE)
    save(client, pictures=[(picture(file_format="PNG", mode="RGBA", color=(0, 0, 0, 0)), "card.png")])
    saved = stored_picture(db)
    assert saved.format == "JPEG" and saved.mode == "RGB"
    assert saved.getpixel((10, 10)) == (255, 255, 255)


def test_huge_picture_is_refused(monkeypatch):
    # Pillow refuses pictures with an absurd number of pixels (a "decompression bomb")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with pytest.raises(recipe_images.ImageProblem, match="too large"):
        recipe_images.prepare(io.BytesIO(picture(size=(400, 300))), 2000)


# ================================================================ the recipe page
def test_anyone_can_see_the_picture(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    (image_id, _, _, _), = stored(db)
    client.get("/logout")
    assert f'src="/recipe_image/{image_id}"' in page(client)
    response = client.get(f"/recipe_image/{image_id}")
    assert response.status_code == 200
    assert response.mimetype == "image/jpeg"
    assert response.headers["Cache-Control"] == "public, max-age=2592000"
    assert Image.open(io.BytesIO(response.data)).format == "JPEG"
    response.close()


def test_unknown_picture(client):
    assert client.get("/recipe_image/999").status_code == 404


def test_no_section_when_there_are_no_pictures(client):
    login_as(client, ALICE)                          # not even for the author
    assert "Original recipe" not in page(client)


def test_recipe_page_only_shows_pictures(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    text = page(client)
    assert "Original recipe" in text
    assert 'type="file"' not in text and "remove_image" not in text


def test_pictures_are_not_printed(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    assert '<div class="hidden-print original-recipe mt-4" id="original">' in page(client)


def test_a_deleted_recipes_pictures_are_hidden_and_come_back_on_restore(client, db):
    login_as(client, ALICE)
    save(client, pictures=[picture()])
    (image_id, _, file_name, _), = stored(db)
    client.post("/delete_recipe", data={"recipe_id": CAKE})
    assert client.get(f"/recipe_image/{image_id}").status_code == 404
    assert os.path.isfile(os.path.join(config.RECIPE_IMAGE_DIR, file_name))      # kept for a restore

    login_as(client, ADMIN)
    client.post("/restore_recipe", data={"recipe_id": CAKE})
    response = client.get(f"/recipe_image/{image_id}")
    assert response.status_code == 200
    response.close()


# ================================================================ download everything
def download(client):
    response = client.get("/download_everything/zip")
    z = zipfile.ZipFile(io.BytesIO(response.data))
    response.close()
    return z


@pytest.fixture
def no_cookbook(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "COOKBOOK_PDF", str(tmp_path / "no_cookbook.pdf"))
    monkeypatch.setattr(app_module, "PC_COOKBOOK_PDF", str(tmp_path / "no_pc_cookbook.pdf"))


def test_download_everything_has_the_pictures_named_after_each_recipe(client, db, no_cookbook):
    login_as(client, ADMIN)
    save(client, pictures=[picture(), picture()])
    save(client, form=SOUP_FORM, pictures=[picture()])
    assert "3 pictures of the original recipes" in page_text(client, "/download_everything")

    z = download(client)
    assert sorted(n for n in z.namelist() if n.startswith("Original recipes/")) == [
        "Original recipes/Chicken Soup.jpg", "Original recipes/Chocolate Cake 2.jpg",
        "Original recipes/Chocolate Cake.jpg"]
    assert Image.open(io.BytesIO(z.read("Original recipes/Chicken Soup.jpg"))).format == "JPEG"
    assert "3 pictures of the original recipes" in z.read("README.txt").decode()


def test_download_without_pictures_says_nothing_about_them(client, no_cookbook):
    login_as(client, ADMIN)
    assert "pictures of the original" not in page_text(client, "/download_everything")
    z = download(client)
    assert "Original recipes" not in z.read("README.txt").decode()


def test_a_missing_picture_file_is_left_out_of_the_download(client, db):
    login_as(client, ADMIN)
    save(client, pictures=[picture()])
    save(client, form=SOUP_FORM, pictures=[picture()])
    (_, _, cake_file, _), _ = stored(db)
    os.remove(os.path.join(config.RECIPE_IMAGE_DIR, cake_file))
    pictures = export.original_pictures(db, config.RECIPE_IMAGE_DIR)
    assert [name for name, _ in pictures] == ["Original recipes/Chicken Soup.jpg"]


def test_deleted_recipes_pictures_are_not_in_the_download(client, db):
    login_as(client, ADMIN)
    save(client, pictures=[picture()])
    client.post("/delete_recipe", data={"recipe_id": CAKE})
    assert export.original_pictures(db, config.RECIPE_IMAGE_DIR) == []
