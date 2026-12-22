"""Read a physical Catan board from a located overhead still."""

from .pieces.buildings import learn_settlement_sizes, load_templates, type_buildings, type_by_building_size
from .pieces.palette import (
    aligned_board_pixels, foreground_pixels, learn_colors,
    opening_palette, piece_masks, smoothed_difference, validate_palette,
)
from .pieces.reader import colored_pieces, legacy_piece_masks, read_aligned_robber, read_robber, single_photo_piece_masks
from .pieces.roads import recheck_roads, reliable_history
from .pixels import image_pixels
from .registration import register_board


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


def occluded_locations(changed, difference, valid, origin, tiles, intersections, lines, width):
    """Flag broad changed regions before sampling pieces at grid locations."""
    import cv2
    import numpy as np

    def kernel(fraction):
        radius = max(1, round(width * fraction))
        return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2)

    broad = (changed & (difference >= 28)).astype(np.uint8)
    # Remove thin seam and piece-sized changes before closing small holes in an obstruction.
    broad = cv2.morphologyEx(broad, cv2.MORPH_OPEN, kernel(.098))
    broad = cv2.morphologyEx(broad, cv2.MORPH_CLOSE, kernel(.035))
    broad = cv2.dilate(broad, kernel(.055)).astype(bool) | ~valid
    points = {}
    for tile in tiles:
        center = np.asarray(tile["frame_xy"])
        samples = center + .55 * (np.asarray(tile["frame_polygon"]) - center)
        points[tile["id"]] = [center, *samples]
    points.update({key: [point] for key, point in intersections.items()})
    for key, line in lines.items():
        first, last = np.asarray(line["frame_endpoints"])
        points[key] = first + np.array([.23, .5, .77])[:, None] * (last - first)
    blocked = set()
    for key, samples in points.items():
        x, y = np.rint(np.asarray(samples) - origin).astype(int).T
        inside = (x >= 0) & (y >= 0) & (x < broad.shape[1]) & (y < broad.shape[0])
        if not inside.all() or broad[y, x].any():
            blocked.add(key)
    return blocked, broad


def read_reference_board(image_bytes, reference, *, player_palette=None, opening_players=None, settlement_sizes=None,
                         detect_buildings=None, diagnostics=None, trace=None, foreground_threshold=28,
                         opening_seen=None, confirmation_frames=2):
    """Read visible locations from a projection of the accepted Setup grid."""
    import numpy as np

    image = image_pixels(image_bytes)
    matching = {} if trace is not None else None
    transform, geometry, registration = register_board(image, reference.registration, trace=matching)
    if trace is not None:
        trace["matching"] = matching
    state = {"status": "alignment_unavailable", "layout_source": "setup_photo",
             "registration": registration, "reference_revision": reference.digest}
    if transform is None:
        return state

    projected_tiles, intersections, lines = geometry
    tiles = [{**tile, **projected_tiles[tile["id"]]} for tile in tiles_with_number_status(reference.layout["tiles"])]
    width = projected_tile_width(lines)
    region, baseline, valid = aligned_board_pixels(image, reference.pixels, transform, intersections, width)
    target = image[region]
    filtered, difference = smoothed_difference(target, baseline, valid, width)
    changed = foreground_pixels(target, baseline, valid, width, allow_tile_shift=True)
    origin = np.array([region[1].start, region[0].start])
    blocked, obstruction = occluded_locations(changed, difference, valid, origin, tiles, intersections, lines, width)
    foreground = region, changed & (difference >= foreground_threshold) & ~obstruction
    if trace is not None:
        from PIL import Image

        trace["images"] = {"registration_warp": Image.fromarray(baseline.astype(np.uint8)),
                           "registration_current": Image.fromarray(target.astype(np.uint8)),
                           "foreground": Image.fromarray(foreground[1]), "occlusion": Image.fromarray(obstruction)}
    visible_tiles = [tile for tile in tiles if tile["id"] not in blocked]
    visible_vertices = {key: point for key, point in intersections.items() if key not in blocked}
    visible_edges = {key: line for key, line in lines.items() if key not in blocked
                     and not blocked.intersection(line["vertex_ids"])}
    blocked.update(lines.keys() - visible_edges.keys())
    robber = read_aligned_robber(filtered, (difference >= 32) & ~obstruction, visible_tiles, origin, width)

    evidence = {}
    learned_opening = False
    if player_palette is not None:
        validate_palette(player_palette, reference.digest)
    elif opening_players is not None:
        colors = learn_colors(image, foreground, visible_vertices, visible_edges, width, opening_players,
                              strict_neutrals=True, evidence=evidence, seen=opening_seen,
                              confirmation_frames=confirmation_frames)
        if colors is not None:
            player_palette = opening_palette(colors, reference.digest, image_bytes)
            learned_opening = True

    state.update(status="reference_snapshot", player_color_status="awaiting_opening")
    masks = {}
    if evidence:
        state["opening_evidence"] = evidence
    if player_palette is not None:
        state.update(player_color_status="locked", player_palette=player_palette)
        masks = piece_masks(image, player_palette["colors"], foreground)
    bounds = [int(value) for value in (region[1].start, region[0].start, region[1].stop, region[0].stop)]
    building_detections = detect_buildings(bounds) if detect_buildings is not None else ()
    empty = reference.pixels, reference.layout["edges"], reference.registration.tile_width
    state.update(piece_snapshot(image, tiles, [tile["frame_xy"] for tile in tiles], visible_vertices, visible_edges,
                                width, empty=empty, building_detections=building_detections, masks=masks, robber=robber))
    state["visibility"] = {key: "occluded" if key in blocked else "visible"
                           for key in (*projected_tiles, *intersections, *lines)}
    if diagnostics is not None:
        diagnostics.update(edges=lines, intersections=intersections, masks=masks,
                           layout={"status": "aligned", "frame_xyxy": bounds, "source": "setup_photo",
                                   "tiles": tiles, "intersections": intersections, "edges": lines,
                                   "grid_to_frame": registration["grid_to_frame"]})
    if learned_opening:
        state["settlement_sizes"] = learn_settlement_sizes(state["buildings"], masks, width)
    elif settlement_sizes:
        type_by_building_size(state["buildings"], masks, width, settlement_sizes)
    return state
