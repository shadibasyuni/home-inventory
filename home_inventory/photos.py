"""Checks, shrinks and saves uploaded photos."""
import io, secrets
from PIL import Image, ImageOps
import db, storage

Image.MAX_IMAGE_PIXELS = 60_000_000


def save_photo(kind, item_id, raw):
    look = {"items": db.item, "things": storage.thing, "places": storage.place}[kind]
    look(item_id)
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((1000, 1000))
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
            im = im.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise db.Invalid("That photo couldn't be read. Use a JPEG, PNG or WebP picture.")
    name = f"{dict(items='', things='t', places='p')[kind]}{item_id}-{secrets.token_hex(6)}.jpg"
    im.save(db.PHOTOS / name, "JPEG", quality=82)
    if kind == "items":
        db.set_photo(item_id, name)
    else:
        storage.set_photo(kind, item_id, name)
    return look(item_id)
