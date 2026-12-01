"""Catalog and review commands for local Catan development images."""
import argparse
import csv
import json
from pathlib import Path
import sqlite3
import sys

from .catalog import SPLITS, add_frame, add_media, add_source, connect, default_db, frame_rows, seed, status
from .annotations import annotate, import_external, import_revision
from .assets import select_image
from .export import export_dataset, export_model
from .assets import review_image

def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=default_db())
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
    frame.add_argument("--media", type=int)
    frame.add_argument("--decoded-frame", type=int)
    frame.add_argument("--time-basis", default="provided")
    frame.add_argument("--crop-xyxy", type=int, nargs=4)
    frame.add_argument("--select", action="store_true", help="Copy into the model workspace")
    select = sub.add_parser("select-image")
    select.add_argument("--frame", type=int, required=True)
    queue = sub.add_parser("queue", help="Export image review/labeling queue as CSV")
    queue.add_argument("--output", type=Path, required=True)
    review = sub.add_parser("review-image")
    review.add_argument("--frame", type=int, required=True)
    review.add_argument("--decision", choices=("approved", "rejected", "unreviewed"), required=True)
    review.add_argument("--notes", required=True)
    labels = sub.add_parser("import-labels")
    labels.add_argument("--frame", type=int, required=True)
    labels.add_argument("--model")
    label_source = labels.add_mutually_exclusive_group(required=True)
    label_source.add_argument("--file", type=Path)
    label_source.add_argument("--external", action="store_true", help="Import the current model label file")
    label_source.add_argument("--revision", type=int, help="Import a revision from another annotation set")
    labels.add_argument("--reviewer", required=True)
    labels.add_argument("--notes", default="")
    labels.add_argument("--allow-empty", action="store_true")
    export = sub.add_parser("export")
    export.add_argument("--model")
    export.add_argument("--version")
    export.add_argument("--output", type=Path)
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
            result = {"frame_id": add_frame(db, args.source, args.file, args.source_seconds,
                                            args.media, args.time_basis, decoded_frame=args.decoded_frame,
                                            crop_xyxy=args.crop_xyxy)}
            if args.select:
                result["image_id"] = select_image(db, result["frame_id"])["image_id"]
        elif args.command == "select-image":
            result = {"image_id": select_image(db, args.frame)["image_id"]}
        elif args.command == "review-image":
            review_image(db, args.frame, args.decision, args.notes)
            result = {"frame_id": args.frame, "review": args.decision}
        elif args.command == "import-labels":
            if args.revision is not None or args.external:
                if not args.model:
                    raise ValueError("Use --model to import another revision or an external edit.")
                if args.external:
                    revision = import_external(db, args.frame, args.model, args.reviewer, args.allow_empty, args.notes)
                else:
                    revision = import_revision(db, args.frame, args.model, args.revision, args.reviewer, args.notes)
            else:
                revision = annotate(db, args.frame, args.file, args.reviewer, args.allow_empty,
                                    args.notes, model=args.model)
            result = {"frame_id": args.frame, "labels": "reviewed"}
            if args.model:
                result.update(model=args.model, revision=revision)
        elif args.command == "export":
            if args.model and args.version and args.output is None:
                result = export_model(db, args.model, args.version)
            elif args.output and args.model is None and args.version is None:
                result = export_dataset(db, args.output)
            else:
                raise ValueError("Use --model and --version, or --output for legacy labels.")
        elif args.command == "queue":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            fields = ["id", "path", "source_id", "group_id", "split", "source_seconds", "review", "label_status", "notes"]
            with args.output.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(dict(row) for row in frame_rows(db))
            result = {"queue": str(args.output.resolve())}
        elif args.command == "sample":
            from ..frame.video import sample_video
            result = sample_video(db, args, args.db.parent / "frames")
        print(json.dumps(result, indent=2))
    finally:
        db.close()


def cli():
    try:
        main()
    except (ValueError, sqlite3.Error, OSError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    cli()
