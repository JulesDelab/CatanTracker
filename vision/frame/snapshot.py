"""Inspect the board and an optional dice tray in one local still."""

import argparse
import json
from pathlib import Path

from ..board.pieces.buildings import template_inputs
from ..board.pieces.palette import PLAYER_COUNTS, load_palette, save_palette
from ..reporting.artifacts import REPORT_VERSION, input_hashes, pipeline_version, write_json
from ..reporting.overlay import write_overlay


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path, help="Native-resolution PNG or JPEG")
    bounds = ("LEFT", "TOP", "RIGHT", "BOTTOM")
    board_input = parser.add_mutually_exclusive_group()
    board_input.add_argument("--board", nargs=4, type=int, metavar=bounds)
    board_input.add_argument("--locate-board", action="store_true",
                             help="Find the board using its blue border and tile center.")
    parser.add_argument("--read-hexes", action="store_true",
                        help="Align the land hexes and read their terrain from a board crop or a full frame.")
    parser.add_argument("--read-pieces", action="store_true",
                        help="Run terrain and piece reading, including with manually selected board bounds.")
    tray_input = parser.add_mutually_exclusive_group()
    tray_input.add_argument("--tray", nargs=4, type=int, metavar=bounds,
                            help="Supply dice-tray bounds manually.")
    tray_input.add_argument("--locate-tray", action="store_true",
                            help="Find the red dice tray. Omit both tray options for a board-only still.")
    parser.add_argument("--output", required=True, type=Path, help="JSON report with a sibling HTML overlay")
    parser.add_argument("--calibration", type=Path, help="Reviewed board layout and reference image for a game snapshot.")
    parser.add_argument("--player-colors", type=Path, help="Saved opening palette for this game.")
    parser.add_argument("--learn-player-colors", type=int, choices=PLAYER_COUNTS, metavar="PLAYERS",
                        help="Learn the palette from this frame of the completed opening placements.")
    parser.add_argument("--legacy-piece-colors", action="store_true",
                        help="Run the old fixed masks for development comparisons.")
    parser.add_argument("--building-templates", type=Path,
                        help="Labeled physical-piece examples for city and settlement classification.")
    parser.add_argument("--history-frame", type=Path, action="append", default=[],
                        help="Earlier clear frame for road corroboration. Repeat for several frames.")
    parser.add_argument("--review", type=Path, help="Optional visual review for this exact image and calibration.")
    parser.add_argument("--weights", type=Path, help="Existing Catan-trained .pt file for object detection.")
    parser.add_argument("--size", default=640, type=int)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--confidence", default=.25, type=float)
    parser.add_argument("--provenance", type=Path, help="Also write the saved pipeline definition and run metadata.")
    args = parser.parse_args()
    read_pieces = args.read_pieces or not (args.board or args.locate_board or args.read_hexes or args.calibration)
    read_layout = args.read_hexes or (read_pieces and args.calibration is None)
    try:
        if args.output.suffix.lower() != ".json":
            raise ValueError("The output path must end in .json")
        if args.image.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            raise ValueError("Use a PNG or JPEG frame")
        if args.size <= 0 or args.size % 32 or not 0 < args.confidence <= 1:
            raise ValueError("Use a positive image size divisible by 32 and confidence in (0, 1]")
        if args.review is not None and args.calibration is None:
            raise ValueError("A snapshot review requires a board calibration")
        if args.history_frame and args.calibration is None:
            raise ValueError("Road corroboration requires a board calibration")
        if args.player_colors is not None and args.calibration is None:
            raise ValueError("Use --calibration with --player-colors")
        if args.learn_player_colors is not None and args.player_colors is None:
            raise ValueError("Use --player-colors to save the opening palette")
        if args.legacy_piece_colors and args.player_colors is not None:
            raise ValueError("Choose either a player palette or the legacy development reader")
        if args.building_templates is not None and not (read_pieces or args.calibration):
            raise ValueError("Use --read-pieces with building templates when selecting a board region")
        image = args.image.resolve(strict=True)
        input_paths = [image, *args.history_frame]
        if args.calibration is not None:
            input_paths.append(args.calibration)
            calibration = json.loads(args.calibration.read_text(encoding="utf-8"))
            input_paths.append(args.calibration.parent / calibration["reference_image"])
        input_paths.extend(path for path in (args.review, args.weights) if path is not None)
        if args.building_templates is not None:
            input_paths.extend(template_inputs(args.building_templates))
        inputs = {path.resolve() for path in input_paths}
        outputs = {args.output.resolve(), args.output.with_suffix(".html").resolve()}
        if args.provenance is not None:
            if args.provenance.suffix.lower() != ".json" or args.provenance.resolve() in outputs:
                raise ValueError("Use a separate .json path for pipeline provenance")
            outputs.add(args.provenance.resolve())
        palette = None
        if args.player_colors is not None:
            if args.player_colors.resolve() in inputs | outputs:
                raise ValueError("Use a separate path for the opening palette")
            if args.player_colors.exists() or args.learn_player_colors is None:
                palette = load_palette(args.player_colors)
                if args.learn_player_colors is not None and len(palette.get("colors", ())) != args.learn_player_colors:
                    raise ValueError("The saved palette has a different player count")
                input_paths.append(args.player_colors)
        if outputs & inputs:
            raise ValueError("Use a separate output path for the snapshot report")
        image_bytes = image.read_bytes()
        from ..pipelines.runner import run_frame

        definition = "calibrated-snapshot" if args.calibration else "automatic-snapshot"
        options = {name: getattr(args, name) for name in (
            "board", "tray", "locate_board", "locate_tray", "read_pieces", "read_hexes",
            "calibration", "legacy_piece_colors", "building_templates", "review", "weights",
            "size", "device", "confidence", "learn_player_colors",
        )}
        run = run_frame(f"{definition}@1", image_bytes, context=palette, options=options, diagnostics=False,
                        history_paths=args.history_frame)
        report = run.result
        report = {"status": report.pop("status"), "image": str(image), "frame_size": report.pop("frame_size"),
                  "report_version": REPORT_VERSION, "pipeline_version": pipeline_version(),
                  "inputs": input_hashes(input_paths), **report}
        if palette is None and args.learn_player_colors is not None and run.context is not None:
            save_palette(args.player_colors, run.context)
        board = report["zones"].get("board", {}).get("frame_xyxy")
        tray = report["zones"].get("tray", {}).get("frame_xyxy")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        overlay = args.output.with_suffix(".html")
        write_overlay(overlay, image, image_bytes, report)
        write_json(args.output, report)
        if args.provenance is not None:
            write_json(args.provenance, run.provenance)
        print(report["status"])
        if args.locate_board and board is not None:
            print(f"Board bounds {board}")
        if args.locate_tray:
            print(f"Dice tray bounds {tray}" if tray is not None else "Dice tray not found")
        if "board_snapshot" in report:
            print(f"Game snapshot {report['board_snapshot']['status']}")
            if "player_color_status" in report["board_snapshot"]:
                print(f"Player colors {report['board_snapshot']['player_color_status']}")
        if read_layout:
            layout = report["board_layout"]
            recognized = sum(tile["terrain"] is not None for tile in layout["tiles"])
            print(f"Hex layout {layout['status']} ({recognized} of 19 terrain tiles recognized)")
        print(f"Report: {args.output}\nOverlay: {overlay}")
    except (OSError, ValueError, KeyError, TypeError, ImportError, RuntimeError) as exc:
        parser.exit(1, f"Error: {exc}\n")
