"""Headless snapshot readers shared by saved approaches and the legacy CLI."""
from ..board.snapshot import read_automatic_board
from ..frame.locator import locate_board, locate_regions, locate_tray
from ..frame.zones import check_zones
from ..training.detector import detect_in_worker


def read_snapshot(image_bytes, args, *, evidence=None):
    details = {} if evidence is not None else None
    locator = {} if evidence is not None else None
    read_pieces = args.read_pieces or not (args.board or args.locate_board or args.read_hexes)
    read_layout = args.read_hexes or read_pieces
    board, tray = args.board, args.tray
    report = {"status": "preview_only", "frame_size": None}
    auto_board = args.locate_board or (board is None and read_layout)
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
    if read_pieces:
        report["board_snapshot"] = read_automatic_board(
            image_bytes, report["board_layout"], building_detections=building_detections,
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
    return report
