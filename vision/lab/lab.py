"""Offline Catan footage catalog. Core commands use only Python's standard library."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CLASSES = ["die", "settlement", "city", "road", "robber", "number_token", "terrain_hex"]
SPLITS = ("train", "val", "test")

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS game_groups (
    id TEXT PRIMARY KEY,
    split TEXT NOT NULL CHECK(split IN ('train','val','test'))
);
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL REFERENCES game_groups(id),
    kind TEXT NOT NULL CHECK(kind IN ('youtube','local')),
    locator TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    provenance TEXT NOT NULL,
    reuse_notes TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS media (
    id INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id),
    path TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL UNIQUE,
    source_start_seconds REAL NOT NULL CHECK(source_start_seconds >= 0),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS frames (
    id INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id),
    media_id INTEGER REFERENCES media(id),
    path TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL UNIQUE,
    source_seconds REAL CHECK(source_seconds >= 0),
    time_basis TEXT NOT NULL,
    width INTEGER CHECK(width > 0),
    height INTEGER CHECK(height > 0),
    review TEXT NOT NULL DEFAULT 'unreviewed'
        CHECK(review IN ('unreviewed','approved','rejected')),
    label_status TEXT NOT NULL DEFAULT 'unlabelled'
        CHECK(label_status IN ('unlabelled','reviewed')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS annotation_revisions (
    id INTEGER PRIMARY KEY,
    frame_id INTEGER NOT NULL REFERENCES frames(id),
    yolo_text TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    notes TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    report_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);
PRAGMA user_version=1;
"""


def now():
    return datetime.now(timezone.utc).isoformat()


def finite_nonnegative(value):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError("Expected a finite nonnegative number")
    return value


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def connect(path):
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, 1):
        db.close()
        raise ValueError(f"Unsupported database schema: {version}")
    db.executescript(SCHEMA)
    return db


def add_source(db, source_id, group, split, kind, locator, title, provenance, reuse_notes):
    if split not in SPLITS:
        raise ValueError("Invalid split")
    for value in (source_id, group, locator, title, provenance, reuse_notes):
        if not str(value).strip():
            raise ValueError("Source identity, provenance and reuse notes must be explicit")
    existing = db.execute("SELECT split FROM game_groups WHERE id=?", (group,)).fetchone()
    if existing and existing["split"] != split:
        raise ValueError(f"Game group {group} already belongs to {existing['split']}; split leakage blocked")
    if kind == "youtube":
        from urllib.parse import urlparse, parse_qs
        url = urlparse(locator)
        if url.hostname not in ("youtube.com", "www.youtube.com") or url.path != "/watch":
            raise ValueError("Use a canonical https://www.youtube.com/watch?v=... URL")
        if url.scheme != "https" or not parse_qs(url.query).get("v"):
            raise ValueError("Invalid YouTube video URL")
        video_ids = parse_qs(url.query)["v"]
        if len(video_ids) != 1:
            raise ValueError("Expected exactly one video ID")
        locator = "https://www.youtube.com/watch?v=" + video_ids[0]
    with db:
        db.execute("INSERT OR IGNORE INTO game_groups VALUES (?,?)", (group, split))
        db.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?,?)", (
            source_id, group, kind, locator, title, provenance, reuse_notes, now()))


def seed(db):
    candidates = [
        ("catan-world-2025", "world-final-2025", "train",
         "https://www.youtube.com/watch?v=rBDWzpjFyjs", "CATAN World Championship 2025",
         "Official CATAN channel. Description: placements 43:55; first roll 49:26; game end 2:12:19. "
         "Description checked 2026-11-16; footage NOT visually audited or downloaded."),
        ("catan-world-2022", "world-final-2022", "val",
         "https://www.youtube.com/watch?v=JyDJqtv4DtU", "CATAN World Championship 2022 (candidate)",
         "Candidate from existing vision plan. Metadata and visual suitability still need checking."),
    ]
    for sid, group, split, url, title, provenance in candidates:
        if not db.execute("SELECT 1 FROM sources WHERE id=?", (sid,)).fetchone():
            add_source(db, sid, group, split, "youtube", url, title, provenance,
                       "Not established; catalog entry only. No media acquired or redistributed.")


def get_source(db, source_id):
    row = db.execute("SELECT s.*,g.split FROM sources s JOIN game_groups g ON g.id=s.group_id "
                     "WHERE s.id=?", (source_id,)).fetchone()
    if not row:
        raise ValueError(f"Unknown source: {source_id}")
    return row


def add_media(db, source, path, offset=0):
    get_source(db, source)
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Media must be a local file")
    offset = finite_nonnegative(offset)
    digest = sha256(path)
    old = db.execute("SELECT * FROM media WHERE sha256=? OR path=?", (digest, str(path))).fetchone()
    if old:
        if old["sha256"] != digest or old["source_id"] != source or old["source_start_seconds"] != offset:
            raise ValueError("Conflicting media identity, origin or offset; register a distinct file")
        return old["id"]
    with db:
        cursor = db.execute("INSERT INTO media(source_id,path,sha256,source_start_seconds,created_at) "
                            "VALUES (?,?,?,?,?)", (source, str(path), digest, offset, now()))
    return cursor.lastrowid


def add_frame(db, source, path, timestamp=None, media_id=None, time_basis="provided", width=None, height=None):
    source_row = get_source(db, source)
    path = Path(path).resolve(strict=True)
    if path.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        raise ValueError("Frames must be local JPG or PNG files")
    if not path.is_file():
        raise ValueError("Frame must be a file")
    if timestamp is not None:
        timestamp = finite_nonnegative(timestamp)
    if media_id is not None:
        media = db.execute("SELECT source_id FROM media WHERE id=?", (media_id,)).fetchone()
        if not media or media["source_id"] != source:
            raise ValueError("Frame and media must have the same source")
    digest = sha256(path)
    old = db.execute("SELECT f.*,s.group_id FROM frames f JOIN sources s ON s.id=f.source_id "
                     "WHERE f.sha256=? OR f.path=?", (digest, str(path))).fetchone()
    if old:
        if old["sha256"] != digest:
            raise ValueError("Registered image changed; preserve the original and register a new file")
        if old["group_id"] != source_row["group_id"]:
            raise ValueError("Identical image found in another game group; duplicate/leakage blocked")
        return old["id"]
    with db:
        cursor = db.execute("INSERT INTO frames(source_id,media_id,path,sha256,source_seconds,time_basis,"
                            "width,height,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                            (source, media_id, str(path), digest, timestamp, time_basis, width, height, now()))
    return cursor.lastrowid


def parse_yolo(text):
    boxes = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 5:
            raise ValueError(f"Label line {line_number}: expected class cx cy width height")
        try:
            cid = int(fields[0])
            cx, cy, width, height = map(float, fields[1:])
        except ValueError as exc:
            raise ValueError(f"Label line {line_number}: invalid numeric value") from exc
        if not 0 <= cid < len(CLASSES):
            raise ValueError(f"Label line {line_number}: unknown class {cid}")
        if not all(math.isfinite(v) for v in (cx, cy, width, height)):
            raise ValueError(f"Label line {line_number}: nonfinite coordinates")
        if width <= 0 or height <= 0 or min(cx-width/2, cy-height/2) < -1e-6 or max(cx+width/2, cy+height/2) > 1+1e-6:
            raise ValueError(f"Label line {line_number}: box must lie inside normalized image bounds")
        boxes.append((cid, cx, cy, width, height))
    return boxes


def annotate(db, frame_id, label_file, reviewer, allow_empty=False, notes=""):
    if not reviewer.strip():
        raise ValueError("Reviewer is required")
    frame = db.execute("SELECT * FROM frames WHERE id=?", (frame_id,)).fetchone()
    if not frame or frame["review"] != "approved":
        raise ValueError("Approve the image's visual suitability before accepting labels")
    if sha256(frame["path"]) != frame["sha256"]:
        raise ValueError("Image changed since registration")
    text = Path(label_file).read_text(encoding="utf-8-sig")
    boxes = parse_yolo(text)
    if not boxes and not allow_empty:
        raise ValueError("Empty labels need --allow-empty after verifying a genuine negative image")
    normalized = "".join(f"{cid} {cx:.8f} {cy:.8f} {w:.8f} {h:.8f}\n" for cid, cx, cy, w, h in boxes)
    with db:
        db.execute("INSERT INTO annotation_revisions(frame_id,yolo_text,reviewer,notes,created_at) VALUES (?,?,?,?,?)",
                   (frame_id, normalized, reviewer, notes, now()))
        db.execute("UPDATE frames SET label_status='reviewed' WHERE id=?", (frame_id,))


def frame_rows(db, split=None, approved=False, labelled=False):
    sql = ("SELECT f.*,s.group_id,s.kind,s.locator,g.split FROM frames f JOIN sources s ON s.id=f.source_id "
           "JOIN game_groups g ON g.id=s.group_id WHERE 1=1")
    values = []
    if split:
        sql += " AND g.split=?"
        values.append(split)
    if approved:
        sql += " AND f.review='approved'"
    if labelled:
        sql += " AND f.label_status='reviewed'"
    return db.execute(sql + " ORDER BY f.id", values).fetchall()


def export_dataset(db, destination):
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError("Export destination already exists; choose a new version directory")
    rows = frame_rows(db, approved=True, labelled=True)
    for split in ("train", "val"):
        if not any(row["split"] == split for row in rows):
            raise ValueError(f"No reviewed, approved {split} images; unlabelled images cannot become negatives")
    labels = {}
    for row in rows:
        if sha256(row["path"]) != row["sha256"]:
            raise ValueError(f"Image {row['id']} changed since registration")
        revision = db.execute("SELECT * FROM annotation_revisions WHERE frame_id=? ORDER BY id DESC LIMIT 1",
                              (row["id"],)).fetchone()
        if not revision:
            raise ValueError(f"Missing annotation revision for image {row['id']}")
        parse_yolo(revision["yolo_text"])
        labels[row["id"]] = revision
    destination.mkdir(parents=True)
    manifest = []
    for row in rows:
        split = row["split"]
        image_dir = destination / "images" / split
        label_dir = destination / "labels" / split
        image_dir.mkdir(parents=True, exist_ok=True)
        label_dir.mkdir(parents=True, exist_ok=True)
        stem = f"frame_{row['id']:08d}"
        image_target = image_dir / (stem + Path(row["path"]).suffix.lower())
        shutil.copy2(row["path"], image_target)
        (label_dir / (stem + ".txt")).write_text(labels[row["id"]]["yolo_text"], encoding="utf-8")
        item = dict(row)
        item.update(export_path=str(image_target.relative_to(destination)), annotation_revision=labels[row["id"]]["id"],
                    reviewer=labels[row["id"]]["reviewer"],
                    label_sha256=sha256(label_dir / (stem + ".txt")))
        manifest.append(item)
    config = {"path": str(destination), "train": "images/train", "val": "images/val",
              "names": dict(enumerate(CLASSES))}
    if any(row["split"] == "test" for row in rows):
        config["test"] = "images/test"
    # JSON is valid YAML and avoids requiring PyYAML for catalog operations.
    (destination / "data.yaml").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (destination / "manifest.json").write_text(json.dumps({"schema_version": 1, "created_at": now(),
        "classes": CLASSES, "frames": manifest}, indent=2), encoding="utf-8")
    return {"dataset": str(destination / "data.yaml"), "frames": len(rows),
            "by_split": {s: sum(r["split"] == s for r in rows) for s in SPLITS}}


def status(db):
    return {
        "sources": [dict(r) for r in db.execute("SELECT s.id,s.kind,s.title,s.group_id,g.split "
                    "FROM sources s JOIN game_groups g ON g.id=s.group_id ORDER BY s.id")],
        "media": db.execute("SELECT COUNT(*) FROM media").fetchone()[0],
        "images": db.execute("SELECT COUNT(*) FROM frames").fetchone()[0],
        "approved_images": db.execute("SELECT COUNT(*) FROM frames WHERE review='approved'").fetchone()[0],
        "reviewed_labels": db.execute("SELECT COUNT(*) FROM frames WHERE label_status='reviewed'").fetchone()[0],
        "experiments": db.execute("SELECT COUNT(*) FROM experiments").fetchone()[0],
        "classes": dict(enumerate(CLASSES)),
        "network": "No download or installation commands are implemented. Models and footage must already be local."
    }


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=ROOT / "data" / "catalog.sqlite3")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Create catalog and seed two candidate YouTube references; no downloads")
    sub.add_parser("status")
    source = sub.add_parser("add-source")
    for name in ("id", "group", "locator", "title", "provenance", "reuse-notes"):
        source.add_argument("--" + name, required=True)
    source.add_argument("--split", choices=SPLITS, required=True)
    source.add_argument("--kind", choices=("youtube", "local"), required=True)
    media = sub.add_parser("add-media")
    media.add_argument("--source", required=True)
    media.add_argument("--file", type=Path, required=True)
    media.add_argument("--source-start-seconds", type=float, default=0)
    frame = sub.add_parser("add-image")
    frame.add_argument("--source", required=True)
    frame.add_argument("--file", type=Path, required=True)
    frame.add_argument("--source-seconds", type=float)
    queue = sub.add_parser("queue", help="Export image review/labeling queue as CSV")
    queue.add_argument("--output", type=Path, required=True)
    review = sub.add_parser("review-image")
    review.add_argument("--frame", type=int, required=True)
    review.add_argument("--decision", choices=("approved", "rejected", "unreviewed"), required=True)
    review.add_argument("--notes", required=True)
    labels = sub.add_parser("import-labels")
    labels.add_argument("--frame", type=int, required=True)
    labels.add_argument("--file", type=Path, required=True)
    labels.add_argument("--reviewer", required=True)
    labels.add_argument("--notes", default="")
    labels.add_argument("--allow-empty", action="store_true")
    export = sub.add_parser("export")
    export.add_argument("--output", type=Path, required=True)
    sample = sub.add_parser("sample", help="Sample a LOCAL video; requires existing OpenCV")
    sample.add_argument("--media", type=int, required=True)
    sample.add_argument("--every-seconds", type=float, default=10)
    sample.add_argument("--limit", type=int, default=100)
    sample.add_argument("--start-seconds", type=float, default=0)
    sample.add_argument("--end-seconds", type=float)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    db = connect(args.db)
    try:
        if args.command == "init":
            seed(db)
            result = status(db)
        elif args.command == "status":
            result = status(db)
        elif args.command == "add-source":
            add_source(db, args.id, args.group, args.split, args.kind, args.locator, args.title, args.provenance, args.reuse_notes)
            result = {"source": args.id}
        elif args.command == "add-media":
            result = {"media_id": add_media(db, args.source, args.file, args.source_start_seconds)}
        elif args.command == "add-image":
            result = {"frame_id": add_frame(db, args.source, args.file, args.source_seconds)}
        elif args.command == "review-image":
            with db:
                if db.execute("UPDATE frames SET review=?,notes=? WHERE id=?",
                              (args.decision, args.notes, args.frame)).rowcount != 1:
                    raise ValueError("Unknown frame")
            result = {"frame_id": args.frame, "review": args.decision}
        elif args.command == "import-labels":
            annotate(db, args.frame, args.file, args.reviewer, args.allow_empty, args.notes)
            result = {"frame_id": args.frame, "labels": "reviewed"}
        elif args.command == "export":
            result = export_dataset(db, args.output)
        elif args.command == "queue":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            fields = ["id", "path", "source_id", "group_id", "split", "source_seconds", "review", "label_status", "notes"]
            with args.output.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(dict(row) for row in frame_rows(db))
            result = {"queue": str(args.output.resolve())}
        elif args.command == "sample":
            if __package__:
                from .vision_runtime import sample_video
            else:
                from vision_runtime import sample_video
            result = sample_video(db, args, args.db.parent / "frames")
        print(json.dumps(result, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, sqlite3.Error, OSError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
