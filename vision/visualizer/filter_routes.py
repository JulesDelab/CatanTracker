"""Experimental filters served beside the recognition results."""

from base64 import b64encode
from functools import lru_cache
from hashlib import sha256
import json
from uuid import uuid4

from ..frame.images import MAX_BYTES
from ..reporting.artifacts import atomic_write, write_json
from .studio import FIXTURES, valid_id


@lru_cache(maxsize=8)
def filter_photo(data):
    from ..experiments.filters.processing import decode_photo

    return decode_photo(data)


def load_photo(studio, photo_id):
    if photo_id in FIXTURES:
        return filter_photo(FIXTURES[photo_id][0].read_bytes())
    valid_id(photo_id)
    path = studio.folder / "filter-inputs" / photo_id
    return filter_photo(path.read_bytes() if path.is_file() else studio.source(photo_id))


def settings_list(studio):
    return [json.loads(path.read_text(encoding="utf-8"))
            for path in sorted((studio.folder / "filter-settings").glob("*.json"))]


def filter_options(studio):
    import cv2

    paths = sorted((studio.folder / "filter-inputs").glob("*.json"))
    uploads = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    samples = [{"id": key, "name": name} for key, (path, name) in FIXTURES.items() if path.is_file()]
    runs = [{"id": item["id"], "name": item["name"]} for item in studio.state()["attempts"]]
    return {"samples": samples + uploads + runs, "maxBytes": MAX_BYTES, "opencv": cv2.__version__,
            "settings": settings_list(studio)}


def upload_filter(studio, image, name):
    filter_photo(image)
    uid = sha256(image).hexdigest()[:32]
    folder = studio.folder / "filter-inputs"
    atomic_write(folder / uid, image)
    write_json(folder / f"{uid}.json", {"id": uid, "name": name})
    return {"id": uid}


def filter_preview(studio, query):
    from ..experiments.filters.processing import crop, encode_png

    if query["view"] not in ("board", "full"):
        raise ValueError("Choose a supported view.")
    return encode_png(crop(load_photo(studio, query["source"]), query["view"]))


def process_filter(studio, settings):
    from ..experiments.filters.processing import encode_png, run

    source = load_photo(studio, settings.get("source"))
    ref_id = settings.get("reference")
    reference = load_photo(studio, ref_id) if ref_id and settings.get("mode") != "color" else None
    filtered, mask, coverage, elapsed = run(source, reference, settings)
    outputs = {name: b64encode(encode_png(pixels)).decode("ascii")
               for name, pixels in (("filtered", filtered), ("mask", mask))}
    return {**outputs, "coverage": coverage, "elapsed": elapsed}


def save_filter(studio, name, settings):
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise ValueError("Enter a name of up to 100 characters.")
    process_filter(studio, settings)
    uid = uuid4().hex
    entry = {"id": uid, "name": name.strip(), "settings": settings}
    write_json(studio.folder / "filter-settings" / f"{uid}.json", entry)
    return entry
