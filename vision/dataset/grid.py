"""Review stable board sites independently of YOLO and export their image crops."""

import json
from math import atan2, cos, dist, sin, sqrt
from statistics import median

from ..board.layout.tokens import DEFAULT_REPLAY_TEMPLATES, NUMBERS, read_tile_number
from ..reporting.artifacts import scratch_directory
from ..training.split import assign_games
from .assets import image_path, select_image, selected_image
from .catalog import SPLITS, frame_rows, now, sha256, transaction
from .export import export_directory

MODEL = "grid-cnn"
HEADS = {"intersection": ["empty", "settlement", "city"], "edge": ["empty", "road"],
         "tile": ["absent", "robber"]}
EXCLUDED = ("unknown", "occluded")
TOKENS = "number-tokens"
WORKFLOWS = {
    MODEL: dict(id=MODEL, title="Grid CNN · Board locations", heads=HEADS, excluded=EXCLUDED),
    TOKENS: dict(id=TOKENS, title="Number tokens · OCR & MobileNet", heads={"number": list(map(str, NUMBERS))},
                 excluded=(*EXCLUDED, "no_token")),
}
SIZE = 64


def workflow_sites(sites, model):
    if model == MODEL:
        return sites
    if model != TOKENS:
        raise ValueError("Unknown crop workflow.")
    # Tile span is twice the hex radius. Match the existing circle search window.
    return {key: {**site, "head": "number", "span": site["span"] * sqrt(3) * .36}
            for key, site in sites.items() if site["head"] == "tile"}


def projected_sites(geometry, crop):
    """Use the selected image's coordinates, even for a crop of a registered recording."""
    tiles, vertices, edges = geometry
    left, top, right, bottom = crop
    sites = {}
    lengths = {key: dist(*edge["frame_endpoints"]) for key, edge in edges.items()}
    side = median(lengths.values())

    def add(key, head, center, span, angle=0):
        x, y = center[0] - left, center[1] - top
        radius = span * (abs(cos(angle)) + abs(sin(angle))) / 2
        if radius <= min(x, y, right - left - x, bottom - top - y):
            sites[key] = dict(head=head, x=x, y=y, span=span, angle=angle)

    for key, point in vertices.items():
        add(key, "intersection", point, .75 * side)
    for key, edge in edges.items():
        (x1, y1), (x2, y2) = edge["frame_endpoints"]
        add(key, "edge", edge["frame_xy"], .8 * lengths[key], atan2(y2 - y1, x2 - x1))
    for key, tile in tiles.items():
        center = tile["frame_xy"]
        add(key, "tile", center, 2 * max(dist(center, point) for point in tile["frame_polygon"]))
    return sites


def grid_history(db, frame, model=MODEL):
    return [{**dict(row), "labels": json.loads(row["labels"])} for row in db.execute(
        "SELECT * FROM grid_revisions WHERE frame_id=? AND workflow=? ORDER BY id DESC", (frame, model))]


def validate_labels(sites, labels, model=MODEL):
    config = WORKFLOWS[model]
    if not isinstance(labels, dict):
        raise ValueError("Expected labels keyed by board location.")
    robbers = 0
    for key, label in labels.items():
        if key not in sites or not isinstance(label, dict) or set(label) - {"class", "color"}:
            raise ValueError("Invalid grid location or label.")
        cls = label.get("class")
        if cls not in config["heads"][sites[key]["head"]] and cls not in config["excluded"]:
            raise ValueError(f"Invalid class for {key}.")
        if "color" in label and (cls not in ("settlement", "city", "road")
                                 or not isinstance(label["color"], str) or not label["color"].strip()):
            raise ValueError(f"Invalid piece color for {key}.")
        robbers += cls == "robber"
    if robbers > 1:
        raise ValueError("Only one tile can contain the robber.")


def save_grid(db, frame, setup, labels, reviewer, notes, base, model=MODEL):
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("Enter a reviewer.")
    with transaction(db):
        row = db.execute("SELECT p.sites,f.review FROM grid_projections p JOIN frames f ON f.id=p.frame_id "
                         "JOIN dataset_game_references r ON r.source_id=f.source_id AND r.setup_run=p.setup_run "
                         "WHERE p.frame_id=? AND p.setup_run=?", (frame, setup)).fetchone()
        if not row:
            raise ValueError("Board Setup changed or alignment is unavailable. Reload the frame.")
        if row["review"] != "approved":
            raise ValueError("Approve image suitability before saving.")
        validate_labels(workflow_sites(json.loads(row["sites"]), model), labels, model)
        previous = db.execute("SELECT * FROM grid_revisions WHERE frame_id=? AND setup_run=? AND workflow=? "
                              "ORDER BY id DESC LIMIT 1", (frame, setup, model)).fetchone()
        values = (json.dumps(labels, sort_keys=True), reviewer.strip(), notes)
        if previous and tuple(previous[k] for k in ("labels", "reviewer", "notes")) == values:
            return previous["id"]
        if base != (previous["id"] if previous else None):
            raise ValueError("Grid labels changed in another review. Reload the frame.")
        if not labels and not previous:
            raise ValueError("Review at least one location first.")
        select_image(db, frame)
        return db.execute("INSERT INTO grid_revisions(frame_id,setup_run,labels,reviewer,notes,created_at,workflow) "
                          "VALUES (?,?,?,?,?,?,?)", (frame, setup, *values, now(), model)).lastrowid


def crop_site(image, site):
    """Map a square of source pixels to a common input size, with roads horizontal."""
    from PIL import Image

    scale = site["span"] / SIZE
    a, b = cos(site["angle"]) * scale, sin(site["angle"]) * scale
    coefficients = (a, -b, site["x"] - (a - b) * SIZE / 2,
                    b, a, site["y"] - (a + b) * SIZE / 2)
    return image.transform((SIZE, SIZE), Image.Transform.AFFINE, coefficients, Image.Resampling.BILINEAR)


def reviewed_frames(db, model):
    for frame in frame_rows(db, approved=True):
        revision = db.execute(
            "SELECT g.*,p.sites FROM grid_revisions g JOIN grid_projections p USING(frame_id,setup_run) "
            "JOIN dataset_game_references r ON r.setup_run=g.setup_run "
            "WHERE g.frame_id=? AND r.source_id=? AND g.workflow=? ORDER BY g.id DESC LIMIT 1",
            (frame["id"], frame["source_id"], model)).fetchone()
        if revision is None:
            continue
        sites = workflow_sites(json.loads(revision["sites"]), model)
        labels = json.loads(revision["labels"])
        validate_labels(sites, labels, model)
        usable = {key: label for key, label in labels.items() if label["class"] not in WORKFLOWS[model]["excluded"]}
        if usable:
            yield dict(frame), revision, sites, usable


def export_grid(db, version, model=MODEL, *, train_percent=None, seed=42):
    from PIL import Image, ImageOps

    config = WORKFLOWS[model]
    if model == TOKENS:
        import numpy as np
        from ..board.layout.setup import load_templates
        templates = load_templates(DEFAULT_REPLAY_TEMPLATES)
    target = export_directory(db, model, version)
    counts = dict.fromkeys(SPLITS, 0)
    samples = []
    with transaction(db):
        if target.exists():
            raise ValueError("Export already exists. Choose another version.")
        target.parent.mkdir(parents=True, exist_ok=True)
        with scratch_directory(target.parent, ".grid-") as scratch:
            staging = scratch / "dataset"
            staging.mkdir()
            inputs = list(reviewed_frames(db, model))
            assign_games([frame for frame, *_ in inputs], train_percent, seed)
            for frame, revision, sites, labels in inputs:
                image = selected_image(db, frame["id"])
                if image is None or sha256(image_path(db, image)) != frame["sha256"]:
                    raise ValueError(f"Model image {frame['id']} is unavailable or changed.")
                with Image.open(image_path(db, image)) as source:
                    pixels = ImageOps.exif_transpose(source).convert("RGB")
                split = frame["split"]
                if model == TOKENS:
                    rgb = np.asarray(pixels)
                for key, label in labels.items():
                    site = sites[key]
                    path = staging / split / site["head"] / label["class"] / f"{image['image_id']}_{key}.png"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    crop_site(pixels, site).save(path)
                    counts[split] += 1
                    evidence = {}
                    if model == TOKENS:
                        tile = {"frame_xy": (site["x"], site["y"]), "terrain": None}
                        evidence["template"] = read_tile_number(rgb, tile, site["span"] / .72, templates)
                    samples.append(dict(path=path.relative_to(staging).as_posix(), sha256=sha256(path),
                                        image_id=image["image_id"], image_sha256=frame["sha256"],
                                        source_id=frame["source_id"], group_id=frame["group_id"], split=split,
                                        source_seconds=frame["source_seconds"], decoded_frame=frame["decoded_frame"],
                                        setup_run=revision["setup_run"], revision=revision["id"],
                                        reviewer=revision["reviewer"], location=key, **site, **label, **evidence))
            for split in ("train", "val"):
                if not counts[split]:
                    raise ValueError(f"No approved, reviewed {split} crops for the current Board Setup.")
            manifest = dict(schema_version=1, model=model, heads=config["heads"], size=SIZE, created_at=now(), samples=samples)
            manifest.update(train_percent=train_percent, split_seed=seed)
            if model == TOKENS:
                manifest["template_sha256"] = sha256(DEFAULT_REPLAY_TEMPLATES)
            (staging / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            staging.rename(target)
    return {"dataset": str(target / "manifest.json"), "by_split": counts}
