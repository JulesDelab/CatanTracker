"""Read a physical Catan board from a located overhead still."""

from collections import Counter
from hashlib import sha256
import json

from .geometry import align_board, board_grid, image_geometry, pixel_point
from .layout.tokens import INVENTORY, NUMBERS
from .pieces.buildings import learn_settlement_sizes, load_templates, type_buildings, type_by_building_size
from .pieces.palette import (
    PLAYER_COUNTS, aligned_board_pixels, board_foreground, foreground_pixels, learn_colors,
    opening_palette, piece_masks, smoothed_difference, validate_palette,
)
from .pieces.reader import colored_pieces, legacy_piece_masks, read_aligned_robber, read_robber, single_photo_piece_masks
from .pieces.roads import recheck_roads, reliable_history
from .pixels import image_pixels


def placements(image, intersections, lines, width, masks, *, empty=None, legacy=False, single_photo=False):
    buildings, first = colored_pieces(image, masks, intersections, lines, width, legacy=legacy, single_photo=single_photo)
    second = recheck_roads(image, masks, lines, width, buildings, first, empty) if masks else []
    return buildings, second if empty is not None else first + second


def piece_snapshot(image, tiles, centers, intersections, lines, width, *, empty=None, prior=(),
                   building_detections=(), building_templates=None, diagnostics=None,
                   masks=None, template_masks=None, legacy=False, robber=None, single_photo=False):
    masks = masks or {}
    buildings, roads = placements(image, intersections, lines, width, masks, empty=empty, legacy=legacy,
                                  single_photo=single_photo)
    if diagnostics is not None:
        diagnostics.update(intersections=intersections, edges=lines, masks=masks)
    if building_detections or (building_templates is not None and template_masks is not None):
        templates = (load_templates(building_templates, image_pixels, template_masks)
                     if building_templates is not None and template_masks is not None else None)
        type_buildings(buildings, intersections, width, building_detections, masks, templates)
    if robber is None:
        robber = read_robber(image, tiles, centers, max(3, round(width * 0.12)))
    return {
        "tiles": tiles,
        "robber": robber,
        "buildings": buildings, "roads": reliable_history(roads, prior),
        "placement_coverage": "partial", "unlisted_locations": "unknown",
    }


def projected_tile_width(lines):
    import numpy as np

    # A regular hex is sqrt(3) side lengths wide. Use the median projected
    # edge so board rotation and modest perspective do not set the probe scale.
    endpoints = np.array([line["frame_endpoints"] for line in lines.values()])
    return float(np.sqrt(3) * np.median(np.linalg.norm(endpoints[:, 1] - endpoints[:, 0], axis=1)))


def tiles_with_number_status(tiles):
    return [{"number": None, "number_source": None,
             "number_status": "not_applicable" if tile["terrain"] == "desert" else "unknown", **tile}
            for tile in tiles]


def read_automatic_board(image_bytes, layout, *, building_detections=(), building_templates=None, diagnostics=None,
                         legacy_piece_colors=False, single_photo_piece_colors=False):
    if layout["status"] != "aligned":
        return {"status": layout["status"], "layout_source": "automatic"}
    intersections, lines = layout["intersections"], layout["edges"]
    width = projected_tile_width(lines)
    tiles = tiles_with_number_status(layout["tiles"])
    centers = [tile["frame_xy"] for tile in tiles]
    image = image_pixels(image_bytes)
    status, masks = "awaiting_opening", None
    if legacy_piece_colors:
        status, masks = "legacy", legacy_piece_masks(image)
    elif single_photo_piece_colors:
        status, masks = "single_photo", single_photo_piece_masks(image)
    return {"status": "automatic_snapshot", "layout_source": "automatic",
            "player_color_status": status,
            **piece_snapshot(image, tiles, centers, intersections, lines, width,
                             building_detections=building_detections, building_templates=building_templates,
                             diagnostics=diagnostics, legacy=legacy_piece_colors,
                             masks=masks, single_photo=status == "single_photo",
                             template_masks=legacy_piece_masks if legacy_piece_colors else None)}


def read_reference_board(image_bytes, bounds, reference_bytes, layout, reference_digest, *,
                         player_palette=None, opening_players=None, settlement_sizes=None,
                         detect_buildings=None, diagnostics=None):
    """Read a game frame against the geometry saved from its empty-board photo."""
    import numpy as np

    image, reference = image_pixels(image_bytes), image_pixels(reference_bytes)
    centers = np.array([tile["frame_xy"] for tile in layout["tiles"]])
    reference_width = projected_tile_width(layout["edges"])
    transform, error = align_board(image, reference, bounds, layout["frame_xyxy"], centers,
                                   anchor_scale=reference_width / 80)
    state = {"status": "unmatched_reference", "layout_source": "setup_photo",
             "alignment_error": round(error, 2) if error is not None else None}
    reframed = transform is None or error > 19
    if reframed:
        from ..frame.locator import locate_board
        from .layout.terrain import read_hex_layout
        from .registration import register_board

        _, located = locate_board(image_bytes)
        current = read_hex_layout(image_bytes, located)
        if current["status"] != "aligned":
            return state
        current_centers = np.array([tile["frame_xy"] for tile in current["tiles"]])
        transform, residual = register_board(image, reference, centers, current_centers, reference_width)
        if transform is None:
            return state
        state.update(alignment_error=None, registration_residual_px=round(residual, 2))

    def project(points):
        return [pixel_point(point) for point in transform(np.asarray(points))]

    intersections = dict(zip(layout["intersections"], project(list(layout["intersections"].values()))))
    height, frame_width = image.shape[:2]
    if not all(0 <= x < frame_width and 0 <= y < height for x, y in intersections.values()):
        return state
    lines = {edge: {**line, "frame_xy": project([line["frame_xy"]])[0],
                    "frame_endpoints": project(line["frame_endpoints"])} for edge, line in layout["edges"].items()}
    current_centers = project(centers)
    tiles = [{**tile, "frame_xy": center, "frame_polygon": project(tile["frame_polygon"])}
             for tile, center in zip(tiles_with_number_status(layout["tiles"]), current_centers)]
    tile_width = projected_tile_width(lines)
    region, baseline, valid = aligned_board_pixels(image, reference, transform, intersections, tile_width)
    target = image[region]
    filtered, difference = smoothed_difference(target, baseline, valid, tile_width)
    changed = foreground_pixels(target, baseline, valid, tile_width, allow_tile_shift=reframed)
    # Confirm the raw color mask's foreground at the smoothed scale.
    foreground = region, changed & (difference >= 28)
    origin = np.array([region[1].start, region[0].start])
    robber = read_aligned_robber(filtered, difference >= 32, tiles, origin, tile_width)
    evidence = {}
    learned_opening = False
    if player_palette is not None:
        validate_palette(player_palette, reference_digest)
    elif opening_players is not None:
        colors = learn_colors(image, foreground, intersections, lines, tile_width, opening_players,
                              strict_neutrals=reframed, evidence=evidence)
        if colors is not None:
            player_palette = opening_palette(colors, reference_digest, image_bytes)
            learned_opening = True

    state.update(status="reference_snapshot", player_color_status="awaiting_opening")
    masks = {}
    if evidence:
        state["opening_evidence"] = evidence
    if player_palette is not None:
        state.update(player_color_status="locked", player_palette=player_palette)
        masks = piece_masks(image, player_palette["colors"], foreground)
    if diagnostics is not None or detect_buildings is not None:
        points = np.asarray(list(intersections.values()))
        margin = round(tile_width * .19)
        left, top = np.maximum(np.floor(points.min(axis=0)).astype(int) - margin, 0)
        right, bottom = np.minimum(np.ceil(points.max(axis=0)).astype(int) + margin + 1, (frame_width, height))
        bounds = [int(left), int(top), int(right), int(bottom)]
    if diagnostics is not None:
        diagnostics["layout"] = {"status": "aligned", "frame_xyxy": bounds, "source": "setup_photo",
                                 "tiles": tiles, "intersections": intersections, "edges": lines}
    building_detections = detect_buildings(bounds) if detect_buildings is not None else ()
    empty = reference, layout["edges"], reference_width
    state.update(piece_snapshot(image, tiles, current_centers, intersections, lines, tile_width, empty=empty,
                                building_detections=building_detections, diagnostics=diagnostics, masks=masks,
                                robber=robber))
    if learned_opening:
        state["settlement_sizes"] = learn_settlement_sizes(state["buildings"], masks, tile_width)
    elif settlement_sizes:
        type_by_building_size(state["buildings"], masks, tile_width, settlement_sizes)
    return state


def read_board(image_bytes, bounds, calibration_path=None, review_path=None, history=(), *,
               layout=None, building_detections=(), building_templates=None, diagnostics=None,
               player_palette=None, opening_players=None, legacy_piece_colors=False, single_photo_piece_colors=False):
    import numpy as np

    if opening_players is not None and opening_players not in PLAYER_COUNTS:
        raise ValueError("Use three or four players for base-game color calibration")
    if legacy_piece_colors and (player_palette is not None or opening_players is not None):
        raise ValueError("Use either an opening palette or the legacy development reader")
    if calibration_path is None:
        if player_palette is not None or opening_players is not None:
            raise ValueError("Player colors require a locked empty-board calibration")
        if review_path is not None or history:
            raise ValueError("Reviewed snapshots and reference-based road history require a calibration")
        if layout is None:
            from .layout.terrain import read_hex_layout

            layout = read_hex_layout(image_bytes, bounds)
        return read_automatic_board(image_bytes, layout, building_detections=building_detections,
                                    building_templates=building_templates, diagnostics=diagnostics,
                                    legacy_piece_colors=legacy_piece_colors,
                                    single_photo_piece_colors=single_photo_piece_colors)

    calibration_bytes = calibration_path.read_bytes()
    calibration = json.loads(calibration_bytes)
    review = None
    if review_path is not None:
        review = json.loads(review_path.read_text(encoding="utf-8"))
        if review["image_sha256"] != sha256(image_bytes).hexdigest() or review["board_id"] != calibration["board_id"]:
            raise ValueError("The board review belongs to a different image or calibration")
    grid, vertices, edges = board_grid()
    centers = np.array(calibration["reference_centers"], dtype=float)
    if centers.shape != (len(grid), 2) or len(calibration["tiles"]) != len(grid):
        raise ValueError("Board calibration must describe all 19 tiles in row order")
    reference_path = calibration_path.parent / calibration["reference_image"]
    reference_bytes = reference_path.read_bytes()
    locked = calibration.get("setup_locked", False)
    if (player_palette is not None or opening_players is not None) and not locked:
        raise ValueError("Player colors require a locked empty-board calibration")
    calibration_digest = sha256(calibration_bytes).hexdigest()
    if player_palette is not None:
        validate_palette(player_palette, calibration_digest)
    if locked:
        numbers = [number for terrain, number in calibration["tiles"] if terrain != "desert"]
        deserts = [number for terrain, number in calibration["tiles"] if terrain == "desert"]
        if (deserts != [None] or any(type(number) is not int for number in numbers)
                or Counter(numbers) != Counter(dict(zip(NUMBERS, INVENTORY)))):
            raise ValueError("The locked map conflicts with the base-game token inventory")
        if calibration["empty_reference_sha256"] != sha256(reference_bytes).hexdigest():
            raise ValueError("The empty-board reference differs from the locked setup")
    image, reference = image_pixels(image_bytes), image_pixels(reference_bytes)
    transform, error = align_board(image, reference, bounds, calibration["reference_bounds"], centers)
    report = {"status": "unmatched_calibration", "board_id": calibration["board_id"],
              "alignment_error": round(error, 2) if error is not None else None}
    if transform is None or error > 19:
        return report

    ideal = np.array([point for _, point in grid])
    affine, _, _, _ = np.linalg.lstsq(np.column_stack([ideal, np.ones(len(ideal))]), centers, rcond=None)

    image_centers = transform(centers)
    sources = calibration.get("token_sources", {})
    tiles = [{"id": tile_id, "terrain": terrain, "number": number, "frame_xy": pixel_point(center),
              "number_status": "not_applicable" if terrain == "desert" else "unknown" if number is None else "calibrated",
              "number_source": sources.get(tile_id)}
             for (tile_id, _), (terrain, number), center in zip(grid, calibration["tiles"], image_centers)]

    def geometry(project_frame):
        def project(point):
            return project_frame(np.array([*point, 1]) @ affine)
        width = abs(project((2, 0))[0] - project((0, 0))[0])
        intersections, lines = image_geometry(project, vertices, edges)
        return intersections, lines, width

    empty = None
    if locked:
        _, reference_lines, reference_width = geometry(lambda points: points)
        empty = (reference, reference_lines, reference_width)

    intersections, lines, tile_width = geometry(transform)
    foreground = (board_foreground(image, reference, transform, intersections, tile_width)
                  if opening_players is not None or player_palette is not None else None)
    if player_palette is None and opening_players is not None:
        colors = learn_colors(image, foreground, intersections, lines, tile_width, opening_players)
        if colors is not None:
            player_palette = opening_palette(colors, calibration_digest, image_bytes)
    if player_palette is not None:
        report.update(player_color_status="locked", player_palette=player_palette)

        def template_masks(pixels):
            return piece_masks(pixels, player_palette["colors"])

        masks = piece_masks(image, player_palette["colors"], foreground)
    elif legacy_piece_colors:
        report["player_color_status"] = "legacy"
        masks, template_masks = legacy_piece_masks(image), legacy_piece_masks
    else:
        report["player_color_status"] = "awaiting_opening"
        masks, template_masks = {}, None

    prior = set()
    used = {sha256(image_bytes).hexdigest()}
    for previous, previous_bounds in history if masks else ():
        digest = sha256(previous).hexdigest()
        if digest in used:
            continue
        used.add(digest)
        pixels = image_pixels(previous)
        alignment, prior_error = align_board(pixels, reference, previous_bounds, calibration["reference_bounds"], centers)
        if alignment is not None and prior_error <= 19:
            locations, edges, width = geometry(alignment)
            if player_palette is not None:
                previous_foreground = board_foreground(pixels, reference, alignment, locations, width)
                previous_masks = piece_masks(pixels, player_palette["colors"], previous_foreground)
            else:
                previous_masks = legacy_piece_masks(pixels)
            _, prior_roads = placements(pixels, locations, edges, width, previous_masks,
                                        empty=empty, legacy=legacy_piece_colors)
            prior.update((road["edge_id"], road["color"]) for road in prior_roads)

    report.update(status="calibrated_snapshot", layout_source="locked_setup" if locked else "reviewed_calibration",
                  **piece_snapshot(image, tiles, image_centers, intersections, lines, tile_width,
                                   empty=empty, prior=prior, building_detections=building_detections,
                                   building_templates=building_templates, diagnostics=diagnostics,
                                   masks=masks, template_masks=template_masks, legacy=legacy_piece_colors))
    if review is not None:
        apply_review(report, review, intersections, lines)
    return report


def apply_review(report, review, intersections, lines):
    tile_id = review["robber_tile_id"]
    tile_points = {tile["id"]: tile["frame_xy"] for tile in report["tiles"]}
    if tile_id not in tile_points or set(review["roads"]) - lines.keys() or set(review["buildings"]) - intersections.keys():
        raise ValueError("The review references a board location that does not exist")
    report["automatic_observations"] = {key: report[key] for key in ("robber", "roads", "buildings")}
    report["robber"] = {"tile_id": tile_id, "frame_xy": tile_points[tile_id], "status": "reviewed"}
    report["roads"] = [{"edge_id": edge_id, **lines[edge_id], "type": "road", "color": color, "status": "reviewed"}
                       for edge_id, color in review["roads"].items()]
    report["buildings"] = []
    for vertex_id, piece in review["buildings"].items():
        if piece["type"] not in (None, "settlement", "city"):
            raise ValueError(f"Invalid building type on reviewed vertex {vertex_id}")
        building = {"vertex_id": vertex_id, "frame_xy": intersections[vertex_id], "type": piece["type"],
                    "color": piece["color"], "status": "reviewed"}
        if piece["type"] is not None:
            building["type_evidence"] = ["visual_review"]
        report["buildings"].append(building)
    report["status"] = "reviewed_snapshot"
