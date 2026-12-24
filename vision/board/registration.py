"""Register current pixels directly to one accepted board image."""

from collections import Counter
from dataclasses import dataclass

import cv2
import numpy as np

from .geometry import BoardTransform, board_grid, grid_geometry
from .layout.outline import GRID_SCALE, OUTLINE, PROBES

RATIO = .74
MATCHES_PER_REGION = 16
MIN_INLIERS = 16
MIN_TILES = 5

# Outline probes sample both sides of the printed land boundary.
GRID_PROBES = PROBES / GRID_SCALE + (0, 6)
GRID_CENTERS = np.array([point for _, point in board_grid()[0]])
GRID_VERTICES = np.array(list(board_grid()[1]))
PERIMETER_EDGES = OUTLINE.reshape(-1, 2, 2) / GRID_SCALE + (0, 6)


@dataclass(frozen=True)
class RegistrationReference:
    transform: BoardTransform
    points: np.ndarray
    descriptors: np.ndarray | None
    regions: list[str]
    perimeter: np.ndarray
    corners: dict
    tile_width: float
    regular_basis: bool = False


def rgb8(image):
    return np.ascontiguousarray(image, dtype=np.uint8)


def sift_features(image, mask=None):
    gray = cv2.cvtColor(rgb8(image), cv2.COLOR_RGB2GRAY)
    factor = min(1., 1400 / max(gray.shape))
    if factor < 1:
        gray = cv2.resize(gray, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
        if mask is not None:
            mask = cv2.resize(mask, gray.shape[::-1], interpolation=cv2.INTER_NEAREST)
    detector = cv2.SIFT_create(nfeatures=5500, contrastThreshold=.017)
    keypoints, descriptors = detector.detectAndCompute(gray, mask)
    points = np.asarray([point.pt for point in keypoints], dtype=np.float32).reshape(-1, 2) / factor
    return points, descriptors


def perimeter_evidence(image, transform):
    rgb = rgb8(image).astype(np.float32)
    # Take a short normal profile through each projected boundary. The strongest
    # transition must look like land on the inner side and blue on the outer side.
    inner = GRID_PROBES[..., 1, :]
    outer = GRID_PROBES[..., 2, :]
    locations = inner[..., None, :] + (outer - inner)[..., None, :] * np.linspace(-1.15, 2.15, 15)[:, None]
    points = transform(locations)
    height, width = rgb.shape[:2]
    x, y = np.moveaxis(points.astype(np.float32), -1, 0)
    samples = cv2.remap(rgb, x.reshape(-1, 15), y.reshape(-1, 15), cv2.INTER_LINEAR).reshape(*x.shape, 3)
    red, green, blue = np.moveaxis(samples, -1, 0)
    water = blue - np.maximum(red + 8, green)
    changes = (water[..., 2:] - water[..., :-2]) / 2
    candidates = (water[..., :-2] < 13) & (water[..., 2:] > -1)
    strongest = np.argmax(np.where(candidates, changes, -np.inf), axis=-1)
    strength = np.take_along_axis(changes, strongest[..., None], axis=-1)[..., 0]
    valid = np.all((x >= 0) & (x < width - 1) & (y >= 0) & (y < height - 1), axis=-1)
    valid &= candidates.any(axis=-1) & (strength >= 5) & (water[..., -1] - water[..., 0] >= 10)
    offsets = np.linspace(-1.15, 2.15, 15)[strongest + 1] - .5
    return np.where(valid, offsets, np.nan)


def visible_corners(transform, offsets):
    inner, outer = GRID_PROBES[..., 1, :], GRID_PROBES[..., 2, :]
    observed = transform((inner + outer) / 2 + (outer - inner) * offsets[..., None])
    incident = {}
    for pair, points in zip(PERIMETER_EDGES, observed):
        points = points[np.isfinite(points).all(axis=1)]
        if len(points) < 3:
            continue
        vx, vy, x, y = cv2.fitLine(points.astype(np.float32), cv2.DIST_L2, 0, .01, .01).ravel()
        line = np.cross([x, y, 1], [x + vx, y + vy, 1])
        for corner in pair:
            incident.setdefault(tuple(np.rint(corner).astype(int)), []).append(line)
    corners = {}
    for corner, lines in incident.items():
        if len(lines) == 2:
            x, y, w = np.cross(*lines)
            if abs(w) >= .25:
                corners[corner] = np.array([x, y]) / w
    return corners


def corner_refinement(image, transform):
    """Refine nearby perimeter corners using intersections of observed land edges."""
    corners = visible_corners(transform, perimeter_evidence(image, transform))
    source, target = [], []
    for corner, measured in corners.items():
        tile_width = np.linalg.norm(transform(corner) - transform(np.array(corner) + (2, 0)))
        if np.linalg.norm(transform(corner) - measured) < tile_width * .11:
            source.append(corner)
            target.append(measured)
    if len(source) < 10:
        return transform, 0
    ideal = np.array(source, dtype=float)
    pixel = np.array(target)
    # A few printed coastline corners can lie away from the true tile seams.
    pixel = (pixel + transform(ideal)) / 2
    matrix, _ = cv2.findHomography(ideal, pixel)
    if matrix is None:
        return transform, 0
    refined = BoardTransform(matrix)
    width = np.linalg.norm(transform((2, 6)) - transform((0, 6)))
    if np.max(np.linalg.norm(refined(GRID_VERTICES) - transform(GRID_VERTICES), axis=1)) > width * .07:
        return transform, 0
    return refined, len(source)


def prepare_reference(image, layout):
    transform = BoardTransform(np.asarray(layout["grid_to_frame"], dtype=float))
    width = np.linalg.norm(transform((2, 6)) - transform((0, 6)))
    mask = np.zeros(image.shape[:2], dtype=np.uint8)
    for tile in layout["tiles"]:
        center = np.asarray(tile["frame_xy"])
        polygon = np.asarray(tile["frame_polygon"])
        # Stay inside printed artwork and away from road and building probes.
        artwork = center + .85 * (polygon - center)
        cv2.fillConvexPoly(mask, np.rint(artwork).astype(np.int32), 255)
        cv2.circle(mask, tuple(np.rint(center).astype(int)), max(2, round(width * .25)), 0, -1)
    perimeter = perimeter_evidence(image, transform)
    border = np.zeros_like(mask)
    for index, samples in enumerate(GRID_PROBES):
        if np.isfinite(perimeter[index]).sum() < 3:
            continue
        band = samples[1:3, 2:4, :].reshape(-1, 2)
        band = cv2.convexHull(np.rint(transform(band)).astype(np.int32))
        cv2.fillConvexPoly(border, band, 255)
    rgb = image.astype(np.int16)
    blue = rgb[..., 2] - np.maximum(rgb[..., 0] + 8, rgb[..., 1]) >= 12
    border[~blue] = 0
    points, descriptors = sift_features(image, mask | border)
    grid_points = transform.inverse()(points)
    distances = np.linalg.norm((grid_points[:, None] - GRID_CENTERS) * GRID_SCALE, axis=-1)
    nearest = distances.argmin(axis=1)
    regions = np.asarray([tile_id for tile_id, _ in board_grid()[0]], dtype="<U8")[nearest]
    if len(points):
        x, y = np.rint(points).astype(int).T
        on_border = border[y.clip(0, border.shape[0] - 1), x.clip(0, border.shape[1] - 1)] > 0
        edge_centers = PERIMETER_EDGES.mean(axis=1)
        for index in np.flatnonzero(on_border):
            edge = np.argmin(np.linalg.norm((grid_points[index] - edge_centers) * GRID_SCALE, axis=1))
            regions[index] = f"border{edge:02}"
    return RegistrationReference(transform, points, descriptors, regions.tolist(), perimeter,
                                 visible_corners(transform, perimeter), width, "grid_to_top_down" in layout)


def reciprocal_matches(source, target):
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    forward = matcher.knnMatch(source, target, k=2)
    reverse = {first.queryIdx: first.trainIdx for first, second in matcher.knnMatch(target, source, k=2)
               if first.distance < RATIO * second.distance}
    return sorted((first for first, second in forward if first.distance < RATIO * second.distance
                   and reverse.get(first.trainIdx) == first.queryIdx), key=lambda match: match.distance)


def fit_matches(source, target, regions, tile_width, *, target_scale=1., trace=None):
    """Cap regional support before fitting and require broad inlier coverage."""
    counts = Counter()
    selected = []
    for index, region in enumerate(regions):
        if counts[region] < MATCHES_PER_REGION:
            selected.append(index)
            counts[region] += 1
    details = {"match_regions": dict(counts), "inlier_regions": {}, "matches": len(selected)}
    if trace is not None:
        for index in selected:
            trace["matches"][index][2] = "selected"
    if len(selected) < MIN_INLIERS or sum(str(region).startswith("T") for region in counts) < MIN_TILES:
        return None, {**details, "reason": "insufficient_match_regions"}
    source, target, regions = np.asarray(source)[selected], np.asarray(target)[selected], np.asarray(regions)[selected]
    target_width = tile_width * target_scale
    matrix, mask = cv2.findHomography(source, target, cv2.RANSAC, max(1.5, target_width * .035),
                                      maxIters=4000, confidence=.997)
    if matrix is None or mask is None:
        return None, {**details, "reason": "no_homography"}
    inliers = mask.ravel().astype(bool)
    if trace is not None:
        for index, inlier in zip(selected, inliers):
            trace["matches"][index][2] = "inlier" if inlier else "outlier"
    spread = Counter(regions[inliers])
    details.update(inlier_regions=dict(spread), inliers=int(inliers.sum()))
    if inliers.sum() < MIN_INLIERS or sum(str(region).startswith("T") for region in spread) < MIN_TILES:
        return None, {**details, "reason": "insufficient_inlier_regions"}
    for points, width in ((source[inliers], tile_width), (target[inliers], target_width)):
        hull = cv2.convexHull(points.astype(np.float32))
        if cv2.contourArea(hull) < 3 * width ** 2 or np.linalg.svd(points - points.mean(axis=0),
                                                                  compute_uv=False)[1] < width * 2.6:
            return None, {**details, "reason": "narrow_inlier_coverage"}
    transform = BoardTransform(matrix)
    residual = np.linalg.norm(transform(source[inliers]) - target[inliers], axis=1)
    details["residual_px"] = float(np.sqrt(np.mean(residual ** 2)))
    if details["residual_px"] > max(1, target_width * .023):
        return None, {**details, "reason": "high_reprojection_residual"}
    return transform, details


def valid_projection(transform, tile_width, height, width, *, full=False, regular_basis=False):
    denominator = GRID_VERTICES @ transform.matrix[2, :2] + transform.matrix[2, 2]
    if not np.isfinite(transform.matrix).all() or np.any(abs(denominator) < 1e-8):
        return False
    if np.min(denominator) * np.max(denominator) <= 0 or np.ptp(denominator) > 1.2 * np.min(abs(denominator)):
        return False
    points = transform(GRID_VERTICES)
    if not np.isfinite(points).all():
        return False
    inside = ((points >= 0) & (points < (width, height))).all(axis=1)
    if inside.mean() < (1 if full else .75):
        return False
    a, b, c = transform([(0, 6), (2, 6), (0, 8)])
    basis = np.stack((b - a, c - a))
    if regular_basis:
        # Compare foreshortening over equal physical distances. Two grid
        # steps span a tile width horizontally and just one side vertically.
        basis[1] *= np.sqrt(3)
    scales = np.linalg.svd(basis, compute_uv=False)
    return (np.linalg.det(basis) > 0 and scales[1] >= max(12, tile_width * .24)
            and scales[0] / scales[1] < 2.6)


def register_board(image, reference, *, trace=None):
    """Return Setup-to-frame homography, projected geometry and alignment diagnostics."""
    if trace is not None:
        trace.update(setup_features=len(reference.points), matches=[])
    if reference.descriptors is None or len(reference.descriptors) < 2:
        return None, None, {"reason": "insufficient_setup_features"}
    points, descriptors = sift_features(image)
    if trace is not None:
        trace["frame_features"] = len(points)
    if descriptors is None or len(descriptors) < 2:
        return None, None, {"reason": "insufficient_frame_features"}
    matches = reciprocal_matches(reference.descriptors, descriptors)
    if not matches:
        return None, None, {"reason": "no_reciprocal_matches"}
    query = [match.queryIdx for match in matches]
    target = points[[match.trainIdx for match in matches]]
    source = reference.points[query]
    if trace is not None:
        trace["matches"] = [[first.tolist(), last.tolist(), "regional_limit"]
                            for first, last in zip(source, target)]
    scale = np.linalg.norm(np.ptp(target, axis=0)) / max(1, np.linalg.norm(np.ptp(source, axis=0)))
    transform, details = fit_matches(source, target, np.asarray(reference.regions)[query], reference.tile_width,
                                     target_scale=float(np.clip(scale, .35, 3)), trace=trace)
    if transform is None:
        return None, None, details
    projected = BoardTransform(transform.matrix @ reference.transform.matrix)
    if trace is not None:
        trace["candidate_homography"] = transform.matrix.tolist()
    if not valid_projection(projected, reference.tile_width, *image.shape[:2], regular_basis=reference.regular_basis):
        return None, None, {**details, "reason": "invalid_projection"}
    current = perimeter_evidence(image, projected)
    comparable = np.isfinite(current) & np.isfinite(reference.perimeter)
    agreeing = comparable & (np.abs(current - reference.perimeter) <= .55)
    edges = agreeing.any(axis=1)
    boundary = projected(GRID_PROBES[edges, 0, 1, :])
    details.update(perimeter_comparable=int(comparable.sum()), perimeter_agreeing=int(agreeing.sum()),
                   perimeter_edges=int(edges.sum()))
    target_width = np.linalg.norm(projected((2, 6)) - projected((0, 6)))
    details["residual_tile_widths"] = float(details["residual_px"] / target_width)
    if details["residual_px"] > max(1, target_width * .023):
        return None, None, {**details, "reason": "high_reprojection_residual"}
    if (comparable.sum() < 28 or agreeing.sum() < .7 * comparable.sum() or edges.sum() < 12
            or np.min(np.ptp(boundary, axis=0)) < target_width * 2.4):
        return None, None, {**details, "reason": "perimeter_unverified"}
    corners = visible_corners(projected, current)
    compared = corners.keys() & reference.corners.keys()
    corner_errors = [np.linalg.norm(corners[key] - transform(reference.corners[key])) for key in compared]
    corner_agreement = sum(bool(error <= target_width * .09) for error in corner_errors)
    details.update(perimeter_corners=len(compared), agreeing_corners=corner_agreement)
    if len(compared) < 4 or corner_agreement < .65 * len(compared):
        return None, None, {**details, "reason": "perimeter_corners_unverified"}
    details["grid_to_frame"] = projected.matrix.tolist()
    details["setup_to_frame"] = transform.matrix.tolist()
    return transform, grid_geometry(projected), details
