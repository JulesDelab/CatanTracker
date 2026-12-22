"""Offline Catan footage catalog. Core commands use only Python's standard library."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager, nullcontext
import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY_DB = ROOT / "lab" / "data" / "catalog.sqlite3"
CURRENT_DB = ROOT / "dataset" / "data" / "catalog.sqlite3"
LEGACY_SET = "legacy-catan-v1"
CLASS_MAP = "catan-yolo-v1"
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

MIGRATION = """
CREATE TABLE annotation_sets (
    id TEXT PRIMARY KEY,
    class_map_version TEXT NOT NULL
);
INSERT INTO annotation_sets VALUES ('legacy-catan-v1', 'catan-yolo-v1');
ALTER TABLE annotation_revisions RENAME TO legacy_revisions;
CREATE TABLE annotation_revisions (
    id INTEGER PRIMARY KEY,
    frame_id INTEGER NOT NULL REFERENCES frames(id),
    yolo_text TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    notes TEXT NOT NULL,
    created_at TEXT NOT NULL,
    annotation_set_id TEXT NOT NULL REFERENCES annotation_sets(id),
    class_map_version TEXT NOT NULL,
    reviewed_empty INTEGER NOT NULL CHECK(reviewed_empty IN (0,1)),
    source_revision_id INTEGER REFERENCES annotation_revisions(id)
);
INSERT INTO annotation_revisions
    SELECT id,frame_id,yolo_text,reviewer,notes,created_at,'legacy-catan-v1','catan-yolo-v1',
           trim(yolo_text)='',NULL FROM legacy_revisions;
DROP TABLE legacy_revisions;
CREATE INDEX reviewed_image_set ON annotation_revisions(frame_id,annotation_set_id,id DESC);
ALTER TABLE frames ADD COLUMN decoded_frame INTEGER CHECK(decoded_frame >= 0);
ALTER TABLE frames ADD COLUMN crop_xyxy TEXT;
CREATE TABLE model_images (
    frame_id INTEGER PRIMARY KEY REFERENCES frames(id),
    image_id TEXT NOT NULL UNIQUE,
    filename TEXT NOT NULL UNIQUE,
    selected_at TEXT NOT NULL
);
CREATE TABLE pending_labels (
    frame_id INTEGER NOT NULL REFERENCES frames(id),
    annotation_set_id TEXT NOT NULL REFERENCES annotation_sets(id),
    revision_id INTEGER NOT NULL REFERENCES annotation_revisions(id),
    PRIMARY KEY (frame_id,annotation_set_id)
);
PRAGMA user_version=2;
"""

FRAME_ORIGINS = """
CREATE TABLE frame_origins (
    id INTEGER PRIMARY KEY,
    frame_id INTEGER NOT NULL REFERENCES frames(id),
    source_id TEXT NOT NULL REFERENCES sources(id),
    media_id INTEGER REFERENCES media(id),
    path TEXT NOT NULL UNIQUE,
    source_seconds REAL CHECK(source_seconds >= 0),
    time_basis TEXT NOT NULL,
    decoded_frame INTEGER CHECK(decoded_frame >= 0),
    crop_xyxy TEXT,
    created_at TEXT NOT NULL
);
INSERT INTO frame_origins(frame_id,source_id,media_id,path,source_seconds,time_basis,decoded_frame,crop_xyxy,created_at)
    SELECT id,source_id,media_id,path,source_seconds,time_basis,decoded_frame,crop_xyxy,created_at FROM frames;
CREATE INDEX frame_origin_image ON frame_origins(frame_id);
PRAGMA user_version=3;
"""

PROPOSALS = """
CREATE TABLE dataset_game_references (
    source_id TEXT PRIMARY KEY REFERENCES sources(id),
    setup_run TEXT NOT NULL,
    start_run TEXT
);
CREATE TABLE dataset_proposal_runs (
    id TEXT PRIMARY KEY,
    frame_id INTEGER NOT NULL REFERENCES frames(id),
    model TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX dataset_proposal_frame ON dataset_proposal_runs(frame_id,model);
CREATE TABLE annotation_proposal_reviews (
    revision_id INTEGER PRIMARY KEY REFERENCES annotation_revisions(id),
    run_id TEXT NOT NULL REFERENCES dataset_proposal_runs(id),
    decisions TEXT NOT NULL
);
PRAGMA user_version=4;
"""

GRID_REVIEWS = """
CREATE TABLE grid_projections (
    frame_id INTEGER NOT NULL REFERENCES frames(id),
    setup_run TEXT NOT NULL,
    sites TEXT NOT NULL,
    PRIMARY KEY (frame_id,setup_run)
);
CREATE TABLE grid_revisions (
    id INTEGER PRIMARY KEY,
    frame_id INTEGER NOT NULL,
    setup_run TEXT NOT NULL,
    labels TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    notes TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (frame_id,setup_run) REFERENCES grid_projections(frame_id,setup_run)
);
CREATE INDEX grid_history ON grid_revisions(frame_id,setup_run,id DESC);
PRAGMA user_version=5;
"""

CROP_WORKFLOWS = """
ALTER TABLE grid_revisions ADD COLUMN workflow TEXT NOT NULL DEFAULT 'grid-cnn';
CREATE INDEX crop_history ON grid_revisions(frame_id,setup_run,workflow,id DESC);
PRAGMA user_version=6;
"""

@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    with db:
        yield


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


def default_db():
    return LEGACY_DB if LEGACY_DB.is_file() and not CURRENT_DB.exists() else CURRENT_DB


def connect(path=None):
    path = Path(path or default_db()).resolve()
    if path == LEGACY_DB and not path.exists() and CURRENT_DB.is_file():
        path = CURRENT_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        migrations = (SCHEMA, MIGRATION, FRAME_ORIGINS, PROPOSALS, GRID_REVIEWS, CROP_WORKFLOWS)
        if db.execute("PRAGMA user_version").fetchone()[0] != len(migrations):
            with transaction(db):
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if not 0 <= version <= len(migrations):
                    raise ValueError(f"Unsupported database schema: {version}")
                for statement in "".join(migrations[version:]).split(";"):
                    if statement.strip():
                        db.execute(statement)
    except BaseException:
        db.close()
        raise
    return db


def add_source(db, source_id, group, split, kind, locator, title, provenance, reuse_notes):
    if split not in SPLITS:
        raise ValueError("Invalid split")
    for value in (source_id, group, locator, title, provenance, reuse_notes):
        if not str(value).strip():
            raise ValueError("Source identity, provenance and reuse notes must be explicit")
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
    with nullcontext() if db.in_transaction else transaction(db):
        existing = db.execute("SELECT split FROM game_groups WHERE id=?", (group,)).fetchone()
        if existing and existing["split"] != split:
            raise ValueError(f"Game group {group} already belongs to {existing['split']}; split leakage blocked")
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
    with transaction(db):
        old = db.execute("SELECT * FROM media WHERE sha256=? OR path=?", (digest, str(path))).fetchone()
        if old:
            if old["sha256"] != digest or old["source_id"] != source or old["source_start_seconds"] != offset:
                raise ValueError("Conflicting media identity, origin or offset; register a distinct file")
            return old["id"]
        cursor = db.execute("INSERT INTO media(source_id,path,sha256,source_start_seconds,created_at) "
                            "VALUES (?,?,?,?,?)", (source, str(path), digest, offset, now()))
    return cursor.lastrowid


def add_frame(db, source, path, timestamp=None, media_id=None, time_basis="provided", width=None, height=None,
              *, decoded_frame=None, crop_xyxy=None):
    source_row = get_source(db, source)
    path = Path(path).resolve(strict=True)
    if path.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        raise ValueError("Frames must be local JPG or PNG files")
    if not path.is_file():
        raise ValueError("Frame must be a file")
    if timestamp is not None:
        timestamp = finite_nonnegative(timestamp)
    if crop_xyxy is not None:
        if (not isinstance(crop_xyxy, (list, tuple)) or len(crop_xyxy) != 4
                or any(type(value) is not int for value in crop_xyxy)):
            raise ValueError("Use four integer crop coordinates.")
        left, top, right, bottom = crop_xyxy
        if not (0 <= left < right and 0 <= top < bottom):
            raise ValueError("The crop must have positive area inside the original frame.")
        crop_xyxy = json.dumps(crop_xyxy)
    if media_id is not None:
        media = db.execute("SELECT source_id FROM media WHERE id=?", (media_id,)).fetchone()
        if not media or media["source_id"] != source:
            raise ValueError("Frame and media must have the same source")
    digest = sha256(path)
    with nullcontext() if db.in_transaction else transaction(db):
        origin = db.execute("SELECT o.*,f.sha256 FROM frame_origins o JOIN frames f ON f.id=o.frame_id "
                            "WHERE o.path=?", (str(path),)).fetchone()
        metadata = (source, media_id, str(path), timestamp, time_basis, decoded_frame, crop_xyxy)
        if origin:
            if origin["sha256"] != digest:
                raise ValueError("Registered image changed; preserve the original and register a new file")
            if metadata != tuple(origin[key] for key in
                    ("source_id", "media_id", "path", "source_seconds", "time_basis", "decoded_frame", "crop_xyxy")):
                raise ValueError("Image path is already registered with different provenance.")
            return origin["frame_id"]
        old = db.execute("SELECT f.id,s.group_id FROM frames f JOIN sources s ON s.id=f.source_id "
                         "WHERE f.sha256=?", (digest,)).fetchone()
        if old and old["group_id"] != source_row["group_id"]:
            raise ValueError("Identical image found in another game group; duplicate/leakage blocked")
        added = now()
        if old:
            frame_id = old["id"]
        else:
            frame_id = db.execute("INSERT INTO frames(source_id,media_id,path,sha256,source_seconds,time_basis,"
                                  "width,height,created_at,decoded_frame,crop_xyxy) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                  (source, media_id, str(path), digest, timestamp, time_basis, width, height, added,
                                   decoded_frame, crop_xyxy)).lastrowid
        db.execute("INSERT INTO frame_origins(frame_id,source_id,media_id,path,source_seconds,time_basis,"
                   "decoded_frame,crop_xyxy,created_at) VALUES (?,?,?,?,?,?,?,?,?)", (frame_id, *metadata, added))
        return frame_id


def frame_origins(db, frame_id):
    return db.execute("SELECT * FROM frame_origins WHERE frame_id=? ORDER BY id", (frame_id,)).fetchall()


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


