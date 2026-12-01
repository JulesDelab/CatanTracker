"""Headless snapshot readers shared by saved approaches and the legacy CLI."""
from ..board.snapshot import read_board
from ..frame.locator import locate_board, locate_regions, locate_tray
from ..frame.zones import check_zones
from ..training.detector import detect_in_worker


def read_snapshot(image_bytes, args, *, palette=None, history_frames=(), evidence=None):
    details = {} if evidence is not None else None
    locator = {} if evidence is not None else None
    read_pieces = args.read_pieces or not (args.board or args.locate_board or args.read_hexes or args.calibration)
    read_layout = args.read_hexes or (read_pieces and args.calibration is None)
    board, tray = args.board, args.tray
    report = {"status": "preview_only", "frame_size": None}
    auto_board = args.locate_board or (board is None and (read_layout or args.calibration is not None))
    if auto_board and args.locate_tray:
        report["frame_size"], located = locate_regions(image_bytes, diagnostics=locator)
        board, tray = located["board"], located["tray"]
    elif auto_board:
        report["frame_size"], board = locate_board(image_bytes, diagnostics=locator)
    elif args.locate_tray:
        report["frame_size"], tray = locate_tray(image_bytes, board_bounds=board, diagnostics=locator)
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
        detect_in_worker(args, image_bytes, zones, report)
    board_zone = report["zones"].get("board", {})
    building_detections = board_zone.get("detections") or ()
    if args.calibration is not None:
        if board is None:
            report["board_snapshot"] = {"status": "board_not_found"}
        else:
            try:
                history = []
                for previous in history_frames:
                    previous_bounds = locate_board(previous)[1] if auto_board else board
                    if previous_bounds is not None:
                        history.append((previous, previous_bounds))
                report["board_snapshot"] = read_board(
                    image_bytes, board, args.calibration, args.review, history,
                    building_detections=building_detections,
                    building_templates=args.building_templates, player_palette=palette,
                    opening_players=args.learn_player_colors if palette is None else None,
                    legacy_piece_colors=args.legacy_piece_colors, diagnostics=details,
                )
                learned = report["board_snapshot"].get("player_palette")
                if args.learn_player_colors is not None and palette is None and learned is not None:
                    palette = learned
            except (KeyError, TypeError) as exc:
                raise ValueError(f"Invalid board calibration or review: {exc}") from exc
    elif read_pieces:
        report["board_snapshot"] = read_board(
            image_bytes, board, layout=report["board_layout"], building_detections=building_detections,
            building_templates=args.building_templates, legacy_piece_colors=args.legacy_piece_colors, diagnostics=details,
        )
    if evidence is not None:
        from PIL import Image

        for old, key in (("mask", "locator_mask"), ("tray_mask", "tray_locator_mask")):
            if old in locator:
                evidence[key] = locator[old]
        if details:
            evidence["alignment"] = {"vertices": details["intersections"], "edges": details["edges"]}
            left, top, right, bottom = board
            evidence["masks"] = {color: Image.fromarray(mask[top:bottom, left:right])
                                 for color, mask in details["masks"].items()}
    return report, palette
