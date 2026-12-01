"""Run the existing vision readers and serialize their intermediate outputs."""

from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

from ..board.geometry import CORNER_OFFSETS, board_grid
from ..board.layout.tokens import read_tile_number
from ..board.pixels import image_pixels
from ..board.snapshot import projected_tile_width, read_board, read_reference_board
from ..frame.locator import locate_board, locate_regions, locate_tray
from ..frame.zones import check_zones


MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 16_000_000


def image_size(data):
    try:
        from PIL import Image, ImageOps, UnidentifiedImageError
    except ImportError as exc:
        raise RuntimeError("Pillow is required. Start the visualizer with the project's vision Python.") from exc

    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as source:
            if source.width * source.height > MAX_PIXELS:
                raise ValueError("Choose an image with at most 16 megapixels.")
            frame = ImageOps.exif_transpose(source)
            frame.load()
            return list(frame.size)
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError) as exc:
        raise ValueError("Choose a readable PNG or JPEG image under 16 megapixels.") from exc


def png_url(image):
    from PIL import Image

    image.thumbnail((720, 720), Image.Resampling.NEAREST)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + b64encode(buffer.getvalue()).decode("ascii")


def board_map_geometry():
    tiles, vertices, edges = board_grid()
    return {
        "centers": dict(tiles),
        "vertices": {vertex_id: point for point, vertex_id in vertices.items()},
        "edges": {f"E{index:02d}": pair for index, pair in enumerate(edges, 1)},
        "corners": CORNER_OFFSETS,
    }


def run_detector(image, zones, weights):
    # The lab disables outbound socket connections in its own process.
    job = json.dumps({"zones": zones, "weights": str(weights)})
    try:
        process = subprocess.run(
            [sys.executable, "-B", "-m", "vision.visualizer.detector", job],
            cwd=Path(__file__).resolve().parents[2], input=image, capture_output=True, timeout=120,
        )
        result = json.loads(process.stdout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("The detector exceeded two minutes on this frame.") from exc
    except ValueError as exc:
        raise RuntimeError("The detector process did not return a result. Check the local runtime and checkpoint.") from exc
    if process.returncode:
        raise RuntimeError(result.get("error", "The local detector failed."))
    return result


def review_comparison(image, state, review_path):
    review = json.loads(review_path.read_text(encoding="utf-8"))
    if review["image_sha256"] != sha256(image).hexdigest() or state.get("board_id", review["board_id"]) != review["board_id"]:
        return None

    roads = {(piece["edge_id"], piece["color"]) for piece in state["roads"]}
    reviewed_roads = set(review["roads"].items())
    buildings = {piece["vertex_id"] for piece in state["buildings"]}
    reviewed_buildings = set(review["buildings"])
    return {
        "roads": {"matches": len(roads & reviewed_roads), "reviewed": len(reviewed_roads),
                  "extra": len(roads - reviewed_roads)},
        "buildings": {"matches": len(buildings & reviewed_buildings), "reviewed": len(reviewed_buildings),
                      "extra": len(buildings - reviewed_buildings)},
        "robber_tile": review["robber_tile_id"],
    }


def add_board_result(result, state, details):
    from PIL import Image

    result["board"] = state
    if details:
        left, top, right, bottom = result["zones"]["board"]
        result["alignment"] = {"edges": details["edges"], "vertices": details["intersections"]}
        result["map"] = board_map_geometry()
        result["masks"] = {color: png_url(Image.fromarray(mask[top:bottom, left:right]))
                           for color, mask in details["masks"].items()}


def inspect_game_frame(image, reference, *, player_palette=None, opening_players=None, settlement_sizes=None,
                       weights=None):
    size = image_size(image)
    factors = [after / before for after, before in zip(size, reference.size)]
    board = [round(value * factors[index % 2]) for index, value in enumerate(reference.layout["frame_xyxy"])]
    result = {"preset": "read", "size": size, "region": "auto", "tray_region": "skip", "zones": {}}

    def detect_buildings(bounds):
        result["detector"] = run_detector(image, {"board": bounds}, weights)
        return result["detector"]["zones"]["board"]["detections"]

    details = {}
    state = read_reference_board(image, board, reference.image, reference.layout, reference.digest,
                                 player_palette=player_palette, opening_players=opening_players,
                                 settlement_sizes=settlement_sizes,
                                 detect_buildings=detect_buildings if weights is not None else None,
                                 diagnostics=details)
    if details:
        result["hex_layout"] = details["layout"]
        result["zones"]["board"] = details["layout"]["frame_xyxy"]
    add_board_result(result, state, details)
    return result


def inspect(image, *, preset, region, manual_board=None, tray=None, find_tray=None, full_tray=False,
            calibration=None, weights=None, review_path=None, player_palette=None, opening_players=None,
            legacy_piece_colors=False, number_templates=None):
    size = image_size(image)
    if full_tray:
        return {"preset": preset, "size": size, "region": "skip", "tray_region": "full",
                "zones": {"tray": [0, 0, *size]}}

    locator = {}
    if find_tray is None:
        find_tray = preset == "find" and tray is None and region == "auto"
    tray_region = "auto" if find_tray else "manual" if tray is not None else "skip"
    if region == "auto" and find_tray:
        _, located = locate_regions(image, diagnostics=locator)
        board, tray = located["board"], located["tray"]
    elif region == "auto":
        _, board = locate_board(image, diagnostics=locator)
    elif region == "full":
        board = [0, 0, *size]
    else:
        board = manual_board
    if region != "auto" and find_tray:
        _, tray = locate_tray(image, board_bounds=board, diagnostics=locator)
    reads_pieces = preset == "read" or (preset == "layout" and calibration is not None)
    reads_layout = preset in {"layout", "read"}
    layout = None
    if reads_layout and (board is not None or (region == "auto" and tray is None)):
        from ..board.layout.terrain import read_hex_layout

        layout = read_hex_layout(image, board)
        if layout["status"] == "aligned":
            if board is None:
                board = layout["frame_xyxy"]
            pixels = image_pixels(image) if number_templates is not None else None
            width = projected_tile_width(layout["edges"]) if pixels is not None else None
            for tile in layout["tiles"]:
                tile.update(read_tile_number(pixels, tile, width, number_templates))
    zones = {name: bounds for name, bounds in (("board", board), ("tray", tray)) if bounds is not None}
    check_zones(zones, size)

    result = {"preset": preset, "size": size, "region": region, "tray_region": tray_region, "zones": zones}
    if "mask" in locator:
        result["locator_mask"] = png_url(locator["mask"])
    if "tray_mask" in locator:
        result["tray_locator_mask"] = png_url(locator["tray_mask"])
    building_detections = ()
    if board and weights is not None and preset in {"read", "layout", "detect"}:
        # The tray is only a framing preview in the visualizer.
        result["detector"] = run_detector(image, {"board": board}, weights)
        building_detections = result["detector"]["zones"]["board"]["detections"]
    if layout is not None:
        result["hex_layout"] = layout
        result["map"] = board_map_geometry()
    if reads_pieces and (board is not None or (layout is not None and calibration is None)):
        details = {}
        try:
            state = read_board(image, board, calibration, layout=layout, diagnostics=details,
                               building_detections=building_detections, player_palette=player_palette,
                               opening_players=opening_players, legacy_piece_colors=legacy_piece_colors,
                               single_photo_piece_colors=calibration is None and not legacy_piece_colors)
        except (TypeError, KeyError) as exc:
            raise ValueError("The selected calibration is missing required board data.") from exc
        add_board_result(result, state, details)
        if details.get("masks") and review_path is not None and review_path.is_file():
            comparison = review_comparison(image, state, review_path)
            if comparison is not None:
                result["review_comparison"] = comparison
    elif reads_pieces:
        result["board"] = {"status": "board_not_found"}
    return result
