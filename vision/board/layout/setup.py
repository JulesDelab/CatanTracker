"""Build a local digit bank or inspect the numbers in one Setup image."""

import argparse
import json
from pathlib import Path

from ...pipelines.regions import locate_board
from ...reporting.artifacts import REPORT_VERSION, input_hashes, pipeline_version, write_json
from ..pixels import image_pixels
from ..snapshot import projected_tile_width
from .terrain import read_hex_layout
from .tokens import NUMBERS, SIDE, NormalizedTemplates, ink_mask, token_patch


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_templates(path):
    import numpy as np

    document = read_json(path)
    templates = document["templates"]
    version = document["schema_version"]
    if version not in (1, 2):
        raise ValueError("Unsupported token template schema")
    output = NormalizedTemplates() if version == 2 else {}
    for number in NUMBERS:
        masks = templates[str(number)]
        if not masks or any(len(mask) != SIDE * SIDE or set(mask) - {"0", "1"} for mask in masks):
            raise ValueError(f"Malformed token templates for {number}")
        output[number] = [np.array(list(mask), dtype=int).reshape(SIDE, SIDE).astype(bool) for mask in masks]
    return output


def build_templates(args, image):
    labels = read_json(args.labels)
    _, bounds = locate_board(image)
    layout = read_hex_layout(image, bounds, refine_corners=True)
    if layout["status"] != "aligned":
        raise ValueError("The template frame needs a clear view of the board and its land outline.")
    pixels = image_pixels(image)
    width = projected_tile_width(layout["edges"])
    templates = {str(number): [] for number in NUMBERS}
    tiles = {tile["id"]: tile for tile in layout["tiles"]}
    if labels.keys() - tiles.keys():
        raise ValueError("Use the tile IDs shown on the Setup overlay.")
    for tile_id, label in labels.items():
        number = label["number"]
        if type(number) is not int or number not in NUMBERS or tiles[tile_id]["terrain"] == "desert":
            raise ValueError(f"Invalid template label on {tile_id}")
        patch = token_patch(pixels, tiles[tile_id]["frame_xy"], width)
        mask = ink_mask(patch.rotate(label.get("upright_degrees", 0))) if patch is not None else None
        if mask is None:
            raise ValueError(f"Token on {tile_id} is too blurred or bright for a template")
        templates[str(number)].append("".join(str(value) for value in mask.ravel()))
    if any(not masks for masks in templates.values()):
        raise ValueError("Template labels must cover every base-game number.")
    return {"schema_version": 1, "templates": templates}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    templates = commands.add_parser("templates", help="Build templates from hand-checked tile labels")
    templates.add_argument("--labels", type=Path, required=True)
    setup = commands.add_parser("resolve", help="Report image readings and check the base-game inventory")
    setup.add_argument("--templates", type=Path, required=True)
    for command in (templates, setup):
        command.add_argument("--frame", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        inputs = [args.frame, args.labels if args.command == "templates" else args.templates]
        if args.output.suffix.lower() != ".json":
            raise ValueError("The output path must end in .json")
        if args.output.resolve() in {path.resolve() for path in inputs}:
            raise ValueError("Use a separate output path for the generated report")
        image = args.frame.read_bytes()
        if args.command == "templates":
            document = build_templates(args, image)
        else:
            from ...pipelines.runner import run_frame

            run = run_frame("photo-game@2", image, options={"number_templates": args.templates},
                            diagnostics=False)
            if run.issue:
                raise ValueError(run.issue)
            document = {"schema_version": 2, "layout": run.result["hex_layout"]}
        write_json(args.output, {**document, "report_version": REPORT_VERSION, "pipeline_version": pipeline_version(),
                                 "inputs": input_hashes(inputs)})
        print(args.output)
        return 0
    except (OSError, ValueError, KeyError, TypeError, ImportError) as exc:
        parser.exit(1, f"Error: {exc}\n")
