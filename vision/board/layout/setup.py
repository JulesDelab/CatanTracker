"""Build token templates and resolve a board from saved, empty setup frames."""

import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from html import escape
import json
from pathlib import Path

from ...frame.locator import locate_board
from ...reporting.artifacts import (
    REPORT_VERSION,
    atomic_write,
    input_hashes,
    pipeline_version,
    prune_setup_reference,
    write_json,
)
from ..geometry import align_board, board_grid
from ..pixels import image_pixels
from .tokens import INVENTORY, NUMBERS, SIDE, ink_mask, score_token, token_patch


def best_layouts(scores, inventory=INVENTORY):
    """Return the two highest-scoring distinct layouts, with deterministic ties."""
    if len(scores) != sum(inventory) or any(len(row) != len(NUMBERS) for row in scores):
        raise ValueError("Token scores must match the inventory")

    @lru_cache(maxsize=None)
    def solve(remaining):
        index = len(scores) - sum(remaining)
        if index == len(scores):
            return ((0, ()),)
        results = []
        for column, count in enumerate(remaining):
            if count:
                rest = remaining[:column] + (count-1,) + remaining[column+1:]
                results.extend((scores[index][column] + score, (NUMBERS[column],) + layout)
                               for score, layout in solve(rest))
        return tuple(sorted(results, key=lambda result: (-result[0], result[1]))[:2])

    return solve(tuple(inventory))


def evidence(rows, layout):
    supported = {}
    for index, (row, number) in enumerate(zip(rows, layout)):
        value = row[NUMBERS.index(number)]
        if value >= 480 and value >= max(row) - 130:
            supported[index] = "visual"
    remaining = Counter(dict(zip(NUMBERS, INVENTORY)))
    remaining.subtract(layout[index] for index in supported)
    if len([number for number, count in remaining.items() if count > 0]) == 1:
        for index in range(len(layout)):
            supported.setdefault(index, "inventory")
    return supported


def resolve_scores(frame_scores):
    """Combine clear token scores and check agreement across independent frames."""
    usable = [rows for rows in frame_scores if any(row is not None for row in rows)]
    rows = []
    for index in range(18):
        present = [frame[index] for frame in usable if frame[index] is not None]
        rows.append(tuple(round(sum(column) / len(column)) for column in zip(*present))
                    if present else (0,) * len(NUMBERS))
    ((score, layout), (next_score, alternative)) = best_layouts(rows)
    supported = evidence(rows, layout)
    differing = {index for index, pair in enumerate(zip(layout, alternative)) if pair[0] != pair[1]}
    agreed = len(usable) >= 3 and score - next_score >= 40
    # Incomplete views may corroborate a directly observed token, but do not count
    # as complete votes unless the inventory uniquely supplies their missing values.
    votes = 0
    for frame in usable:
        complete = [row if row is not None else (0,) * len(NUMBERS) for row in frame]
        ((first, vote), (second, _)) = best_layouts(complete)
        if first - second >= 40 and len(evidence(complete, vote)) == len(vote):
            votes += 1
            if vote != layout:
                agreed = False
                differing.update(index for index, pair in enumerate(zip(vote, layout)) if pair[0] != pair[1])
    agreed = agreed and votes >= 3 and len(supported) == len(layout)
    inspect = set(range(len(layout))) - supported.keys()
    if not agreed:
        inspect.update(differing)
    return layout, rows, supported, sorted(inspect), agreed


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def calibration_data(path):
    import numpy as np

    layout = read_json(path)
    centers = np.array(layout["reference_centers"], dtype=float)
    tiles = layout["tiles"]
    terrains = Counter(terrain for terrain, _ in tiles)
    permitted = Counter(fields=4, forest=4, pasture=4, hills=3, mountains=3, desert=1)
    if centers.shape != (19, 2) or not np.isfinite(centers).all() or terrains != permitted:
        raise ValueError("Calibration must contain 19 centered base-game tiles and the standard terrain inventory")
    bounds = layout["reference_bounds"]
    if len(bounds) != 4 or not (0 <= bounds[0] < bounds[2] and 0 <= bounds[1] < bounds[3]):
        raise ValueError("Invalid board bounds in calibration")
    reference_path = path.parent / layout["reference_image"]
    reference = image_pixels(reference_path.read_bytes())
    return layout, centers, reference, reference_path


def aligned_tokens(path, layout, centers, reference, use_locator):
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    pixels = image_pixels(data)
    bounds = locate_board(data)[1] if use_locator else layout["reference_bounds"]
    if bounds is None:
        return digest, None
    transform, error = align_board(pixels, reference, bounds, layout["reference_bounds"], centers)
    if transform is None or error > 19:
        return digest, None
    current_centers = transform(centers)
    width = abs(current_centers[1, 0] - current_centers[0, 0])
    patches = [token_patch(pixels, point, width) for point in current_centers]
    board_bounds = transform([layout["reference_bounds"][:2], layout["reference_bounds"][2:]])
    pixel_bounds = [round(float(value)) for row in board_bounds for value in row]
    pixel_bounds = [max(0, pixel_bounds[0]), max(0, pixel_bounds[1]),
                    min(pixels.shape[1], pixel_bounds[2]), min(pixels.shape[0], pixel_bounds[3])]
    return digest, (data, pixel_bounds, current_centers.tolist(), patches, error)


def build_templates(args):
    layout, centers, reference, reference_path = calibration_data(args.geometry)
    labels = read_json(args.labels)
    _, aligned = aligned_tokens(args.frame, layout, centers, reference, args.locate_board)
    if aligned is None:
        raise ValueError("Template frame could not be aligned with the calibration")
    templates = {str(number): [] for number in NUMBERS}
    for ((tile_id, _), (terrain, _), patch) in zip(board_grid()[0], layout["tiles"], aligned[3]):
        if tile_id not in labels:
            continue
        label = labels[tile_id]
        number, degrees = label["number"], label.get("upright_degrees", 0)
        if terrain == "desert" or str(number) not in templates:
            raise ValueError(f"Invalid template label on {tile_id}")
        mask = ink_mask(patch.rotate(degrees)) if patch is not None else None
        if mask is None:
            raise ValueError(f"Token on {tile_id} is too blurred or bright for a template")
        templates[str(number)].append("".join(str(value) for value in mask.ravel()))
    unknown = labels.keys() - {tile_id for tile_id, _ in board_grid()[0]}
    if unknown or any(not masks for masks in templates.values()):
        raise ValueError("Template labels must use valid tile IDs and cover every base-game number")
    write_json(args.output, {"schema_version": 1, "report_version": REPORT_VERSION,
                             "pipeline_version": pipeline_version(), "templates": templates,
                             "inputs": input_hashes([args.geometry, reference_path, args.frame, args.labels])})


def load_templates(path):
    import numpy as np

    document = read_json(path)
    templates = document["templates"]
    if document["schema_version"] != 1:
        raise ValueError("Unsupported token template schema")
    output = {}
    for number in NUMBERS:
        masks = templates[str(number)]
        if not masks or any(len(mask) != SIDE * SIDE or set(mask) - {"0", "1"} for mask in masks):
            raise ValueError(f"Malformed token templates for {number}")
        output[number] = [np.array(list(mask), dtype=int).reshape(SIDE, SIDE).astype(bool) for mask in masks]
    return output


def confirm_numbers(path, setup_id, tile_ids):
    confirmation = read_json(path)
    if confirmation["setup_id"] != setup_id:
        raise ValueError("The confirmation belongs to a different setup frame set")
    numbers = confirmation["numbers"]
    if numbers.keys() != set(tile_ids) or any(type(value) is not int for value in numbers.values()):
        raise ValueError("Confirm every non-desert tile by its tile ID and integer number")
    if Counter(numbers.values()) != Counter(dict(zip(NUMBERS, INVENTORY))):
        raise ValueError("The confirmation conflicts with the base-game token inventory")
    return tuple(numbers[tile] for tile in tile_ids)


def write_review_html(path, proposal):
    rows = []
    for tile, ranked in proposal["candidates"].items():
        mark = " · Check" if tile in proposal["review_tiles"] else ""
        choices = ", ".join(str(value) for value, _ in ranked[:3])
        rows.append(f"<tr><th>{tile}</th><td>{proposal['numbers'][tile]}{mark}</td><td>{choices}</td></tr>")
    instructions = escape(proposal["status"].replace("_", " ").capitalize())
    contents = ("<!doctype html><meta charset=utf-8><title>Catan setup</title><h1>Board setup</h1>"
                f"<p>{instructions}</p><table><thead><tr><th>Tile</th><th>Proposed number</th>"
                "<th>Top readings</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>")
    atomic_write(path, contents.encode("utf-8"))


def resolve_setup(args):
    layout, centers, reference, reference_path = calibration_data(args.geometry)
    templates = load_templates(args.templates)
    provenance_paths = [args.geometry, reference_path, args.templates, *args.frame]
    inputs = input_hashes(provenance_paths)
    setup_id = sha256(json.dumps([entry["sha256"] for entry in inputs]).encode()).hexdigest()
    tile_ids = [tile_id for (tile_id, _), (terrain, _) in zip(board_grid()[0], layout["tiles"]) if terrain != "desert"]
    numbered = [index for index, (terrain, _) in enumerate(layout["tiles"]) if terrain != "desert"]
    hashes, scores, frames = set(), [], []
    for path in args.frame:
        digest, aligned = aligned_tokens(path, layout, centers, reference, args.locate_board)
        if digest in hashes or aligned is None:
            continue
        hashes.add(digest)
        rows = [score_token(aligned[3][index], templates) for index in numbered]
        scores.append(rows)
        frames.append((sum(row is not None for row in rows), -aligned[4], path, digest, aligned))
    if not frames:
        raise ValueError("No setup frame could be aligned with the board")

    numbers, rows, sources, inspect, agreed = resolve_scores(scores)
    if args.confirm is not None:
        numbers = confirm_numbers(args.confirm, setup_id, tile_ids)
        sources = dict.fromkeys(range(len(numbers)), "setup_confirmed")
        inspect, agreed = [], True
        inputs += input_hashes([args.confirm])

    proposal = {"schema_version": 1, "report_version": REPORT_VERSION,
                "pipeline_version": pipeline_version(), "inputs": inputs,
                "setup_id": setup_id, "status": "locked" if agreed else "needs_review",
                "accepted_frames": len(frames), "numbers": dict(zip(tile_ids, numbers)),
                "review_tiles": [tile_ids[index] for index in inspect],
                "candidates": {tile_id: sorted(zip(NUMBERS, row), key=lambda choice: (-choice[1], choice[0]))
                               for tile_id, row in zip(tile_ids, rows)}}
    proposal_path = args.output.with_suffix(".proposal.json")
    previous = read_json(args.output) if agreed and args.output.is_file() else None
    write_json(proposal_path, proposal)
    write_review_html(proposal_path.with_suffix(".html"), proposal)
    if agreed:
        _, _, path, digest, aligned = max(frames, key=lambda frame: frame[:2])
        reference_output = args.output.with_name(f"{args.output.stem}.empty-{digest[:16]}{path.suffix.lower()}")
        atomic_write(reference_output, aligned[0])
        resolved = proposal["numbers"]
        calibration = {**layout, "schema_version": 1, "report_version": REPORT_VERSION,
                       "pipeline_version": proposal["pipeline_version"],
                       "inputs": inputs, "setup_id": setup_id, "setup_locked": True,
                       "reference_bounds": aligned[1], "reference_centers": aligned[2],
                       "reference_image": reference_output.name, "empty_reference_sha256": digest,
                       "tiles": [[terrain, resolved.get(tile_id)]
                                 for (tile_id, _), (terrain, _) in zip(board_grid()[0], layout["tiles"])],
                       "token_sources": {tile_id: sources[index] for index, tile_id in enumerate(tile_ids)}}
        write_json(args.output, calibration)
        prune_setup_reference(args.output, previous, reference_output)
    print(f"Setup {proposal['status']}\nReview {proposal_path}")
    return 0 if agreed else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    templates = commands.add_parser("templates", help="Build templates from a hand-checked frame")
    templates.add_argument("--frame", type=Path, required=True)
    templates.add_argument("--labels", type=Path, required=True)
    setup = commands.add_parser("resolve", help="Resolve and lock the number inventory across setup frames")
    setup.add_argument("--frame", type=Path, action="append", required=True)
    setup.add_argument("--templates", type=Path, required=True)
    setup.add_argument("--confirm", type=Path, help="A reviewed proposal JSON with the complete number map")
    for command in (templates, setup):
        command.add_argument("--geometry", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--locate-board", action="store_true", help="Locate the board when its framing changes")
    args = parser.parse_args()
    try:
        if args.output.suffix.lower() != ".json":
            raise ValueError("The output path must end in .json")
        frame_paths = [args.frame] if args.command == "templates" else args.frame
        inputs = [args.geometry, *frame_paths, read_reference_path(args.geometry)]
        if args.command == "templates":
            inputs.append(args.labels)
        else:
            inputs += [args.templates] + ([args.confirm] if args.confirm is not None else [])
        outputs = [args.output]
        if args.command == "resolve":
            outputs.extend([args.output.with_suffix(".proposal.json"), args.output.with_suffix(".proposal.html")])
        if {path.resolve() for path in outputs} & {path.resolve() for path in inputs}:
            raise ValueError("Use a separate output path for the generated setup files")
        if args.command == "templates":
            build_templates(args)
            return 0
        return resolve_setup(args)
    except (OSError, ValueError, KeyError, TypeError, ImportError) as exc:
        parser.exit(1, f"Error: {exc}\n")


def read_reference_path(geometry):
    return geometry.parent / read_json(geometry)["reference_image"]
