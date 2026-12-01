"""Inspect the board and an optional dice tray in one local still."""

import argparse
import json
from pathlib import Path

from ..board.pieces.buildings import template_inputs
from ..board.pieces.palette import PLAYER_COUNTS, load_palette, save_palette
from ..board.snapshot import read_board
from ..reporting.artifacts import REPORT_VERSION, input_hashes, pipeline_version, write_json
from ..reporting.overlay import write_overlay
from .locator import locate_board, locate_regions, locate_tray
from .zones import check_zones, detect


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
        board, tray = args.board, args.tray
        report = {"status": "preview_only", "image": str(image), "frame_size": None,
                  "report_version": REPORT_VERSION, "pipeline_version": pipeline_version(),
                  "inputs": input_hashes(input_paths)}
        auto_board = args.locate_board or (board is None and (read_layout or args.calibration is not None))
        if auto_board and args.locate_tray:
            report["frame_size"], located = locate_regions(image_bytes)
            board, tray = located["board"], located["tray"]
        elif auto_board:
            report["frame_size"], board = locate_board(image_bytes)
        elif args.locate_tray:
            report["frame_size"], tray = locate_tray(image_bytes, board_bounds=board)
        if args.locate_board:
            report["status"] = "board_located" if board is not None else "board_not_found"
            report["board_location_method"] = "color_and_shape"
        if args.locate_tray:
            report["tray_location_method"] = "color_and_shape"
            report["tray_location_status"] = "located" if tray is not None else "not_found"
        if read_layout:
            from ..board.layout.terrain import read_hex_layout

            if board is None and (args.locate_board or tray is not None):
                report["board_layout"] = {"status": "board_not_found", "tiles": []}
            else:
                report["board_layout"] = read_hex_layout(image_bytes, board)
                board = report["board_layout"]["frame_xyxy"]
                if report["status"] == "preview_only":
                    report["status"] = ("hex_layout_read" if report["board_layout"]["status"] == "aligned"
                                        else "hex_alignment_failed")
        zones = {name: box for name, box in (("board", board), ("tray", tray)) if box is not None}
        check_zones(zones, report["frame_size"])
        report["zones"] = {name: {"frame_xyxy": box, "detections": None} for name, box in zones.items()}
        if args.weights and zones:
            detect(args, image_bytes, zones, report)
        board_zone = report["zones"].get("board", {})
        building_detections = board_zone.get("detections") or ()
        if args.calibration is not None:
            if board is None:
                report["board_snapshot"] = {"status": "board_not_found"}
            else:
                try:
                    history = []
                    for path in args.history_frame:
                        previous = path.read_bytes()
                        previous_bounds = locate_board(previous)[1] if auto_board else board
                        if previous_bounds is not None:
                            history.append((previous, previous_bounds))
                    report["board_snapshot"] = read_board(
                        image_bytes, board, args.calibration, args.review, history,
                        building_detections=building_detections,
                        building_templates=args.building_templates, player_palette=palette,
                        opening_players=args.learn_player_colors if palette is None else None,
                        legacy_piece_colors=args.legacy_piece_colors,
                    )
                    learned = report["board_snapshot"].get("player_palette")
                    if args.learn_player_colors is not None and palette is None and learned is not None:
                        save_palette(args.player_colors, learned)
                except (KeyError, TypeError) as exc:
                    raise ValueError(f"Invalid board calibration or review: {exc}") from exc
        elif read_pieces:
            report["board_snapshot"] = read_board(
                image_bytes, board, layout=report["board_layout"], building_detections=building_detections,
                building_templates=args.building_templates, legacy_piece_colors=args.legacy_piece_colors,
            )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        overlay = args.output.with_suffix(".html")
        write_overlay(overlay, image, image_bytes, report)
        write_json(args.output, report)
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
