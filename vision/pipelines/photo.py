"""Run the existing photo readers and collect intermediate evidence."""

from ..board.geometry import CORNER_OFFSETS, board_grid
from ..board.layout.tokens import read_tile_number
from ..board.pixels import image_pixels
from ..board.snapshot import projected_tile_width, read_automatic_board, read_reference_board
from ..images import image_size
from .regions import locate_board, locate_regions, locate_tray
from .zones import check_zones


def board_map_geometry():
    tiles, vertices, edges = board_grid()
    return {
        "centers": dict(tiles),
        "vertices": {vertex_id: point for point, vertex_id in vertices.items()},
        "edges": {f"E{index:02d}": pair for index, pair in enumerate(edges, 1)},
        "corners": CORNER_OFFSETS,
    }


def run_detector(image, zones, weights):
    from ..training.detector import run_worker

    return run_worker(image, zones, weights)


def add_board_result(result, state, details, evidence=None):
    from PIL import Image

    result["board"] = state
    if details:
        left, top, right, bottom = result["zones"]["board"]
        result["alignment"] = {"edges": details["edges"], "vertices": details["intersections"]}
        result["map"] = board_map_geometry()
        if isinstance(evidence, dict):
            evidence["masks"] = {color: Image.fromarray(mask[top:bottom, left:right])
                                 for color, mask in details["masks"].items()}


def inspect_game_frame(image, reference, *, player_palette=None, opening_players=None, settlement_sizes=None,
                       weights=None, evidence=None, foreground_threshold=28,
                       opening_seen=None, confirmation_frames=2):
    size = image_size(image)
    result = {"preset": "read", "size": size, "region": "auto", "tray_region": "skip", "zones": {},
              "map": board_map_geometry()}

    def detect_buildings(bounds):
        result["detector"] = run_detector(image, {"board": bounds}, weights)
        return result["detector"]["zones"]["board"]["detections"]

    details = {}
    trace = {} if isinstance(evidence, dict) else None
    state = read_reference_board(image, reference,
                                 player_palette=player_palette, opening_players=opening_players,
                                 settlement_sizes=settlement_sizes,
                                 opening_seen=opening_seen, confirmation_frames=confirmation_frames,
                                 detect_buildings=detect_buildings if weights is not None else None,
                                 diagnostics=details, trace=trace, foreground_threshold=foreground_threshold)
    if details:
        result["hex_layout"] = details["layout"]
        result["zones"]["board"] = details["layout"]["frame_xyxy"]
    add_board_result(result, state, details, evidence)
    if trace is not None:
        evidence.update(trace.get("images", {}), registration_trace=trace["matching"],
                        registration_setup=reference.image)
    return result


def inspect(image, *, preset, region, find_tray=None,
            weights=None, number_templates=None, orientation=0, refine_corners=False,
            relative_colors=False, evidence=None):
    size = image_size(image)
    if preset not in {"find", "layout", "read"} or region not in {"auto", "full"}:
        raise ValueError("Select a supported preset and board region.")
    locator = {} if isinstance(evidence, dict) else None
    if find_tray is None:
        find_tray = preset == "find" and region == "auto"
    tray_region = "auto" if find_tray else "skip"
    tray = None
    if region == "auto" and find_tray:
        _, located = locate_regions(image, diagnostics=locator)
        board, tray = located["board"], located["tray"]
    elif region == "auto":
        _, board = locate_board(image, diagnostics=locator)
    elif region == "full":
        board = [0, 0, *size]
    if region != "auto" and find_tray:
        _, tray = locate_tray(image, board_bounds=board, diagnostics=locator)
    reads_pieces = preset == "read"
    reads_layout = preset in {"layout", "read"}
    layout = None
    if reads_layout and (board is not None or (region == "auto" and tray is None)):
        from ..board.layout.terrain import read_hex_layout

        layout = read_hex_layout(image, board, orientation=orientation, refine_corners=refine_corners,
                                 relative_colors=relative_colors, evidence=evidence)
        if layout["status"] == "aligned":
            if board is None:
                board = layout["frame_xyxy"]
            pixels = image_pixels(image) if number_templates is not None else None
            width = projected_tile_width(layout["edges"]) if pixels is not None else None
            for tile in layout["tiles"]:
                tile.update(number=None, number_source=None)
                tile.update(read_tile_number(pixels, tile, width, number_templates))
    zones = {name: bounds for name, bounds in (("board", board), ("tray", tray)) if bounds is not None}
    check_zones(zones, size)

    result = {"preset": preset, "size": size, "region": region, "tray_region": tray_region, "zones": zones}
    for original, key in (("mask", "locator_mask"), ("tray_mask", "tray_locator_mask")):
        if locator and original in locator:
            evidence[key] = locator[original]
    building_detections = ()
    if board and weights is not None and preset in {"read", "layout"}:
        # The tray is only a framing preview in the visualizer.
        result["detector"] = run_detector(image, {"board": board}, weights)
        building_detections = result["detector"]["zones"]["board"]["detections"]
    if layout is not None:
        result["hex_layout"] = layout
        result["map"] = board_map_geometry()
    if reads_pieces and layout is not None:
        details = {}
        state = read_automatic_board(image, layout, diagnostics=details,
                                     building_detections=building_detections)
        add_board_result(result, state, details, evidence)
    elif reads_pieces:
        result["board"] = {"status": "board_not_found"}
    return result
