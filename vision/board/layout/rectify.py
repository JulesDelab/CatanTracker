"""Fit the blue frame and printed tile seams in regular hexagon coordinates."""

import cv2
import numpy as np

from ..geometry import BoardTransform, board_grid
from ..registration import valid_projection
from .outline import GRID_SCALE, board_units, rotate


# One unit is a tile side. Keep equal horizontal and vertical pixel scales.
GRID_TO_UNITS = np.array([[GRID_SCALE[0], 0., 0.], [0., .5, -3.], [0., 0., 1.]])
TOP_DOWN = BoardTransform(np.array([[80., 0., 480.], [0., 80., 420.], [0., 0., 1.]]) @ GRID_TO_UNITS)
ANGLES = np.arange(6) * np.pi / 3
HEX = np.column_stack((np.cos(ANGLES), np.sin(ANGLES)))
START, END = board_units(board_grid()[2]).transpose(1, 0, 2)
MID = (START + END) / 2
NORMAL = rotate(END - START, np.pi / 2)
ALONG = MID[:, None] + (END - START)[:, None] * np.linspace(-.36, .36, 17)[None, :, None]


def blue_frame(rgb, bounds):
    left, top, right, bottom = bounds
    crop = rgb[top:bottom, left:right]
    scale = min(1., 1100 / max(crop.shape[:2]))
    if scale < 1:
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    r, g, b = crop.astype(np.int16).transpose(2, 0, 1)
    water = ((b >= r + 20) & (b >= g + 12)).astype(np.uint8)
    water = cv2.morphologyEx(water, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(water, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        area = cv2.contourArea(contour)
        if area < .08 * water.size:
            break
        hull = cv2.convexHull(contour)
        corners = cv2.approxPolyDP(hull, .012 * cv2.arcLength(hull, True), True)[:, 0]
        if len(corners) != 6 or cv2.contourArea(corners) < .95 * area:
            continue
        corners = (corners + .5) / scale - .5 + (left, top)
        # Each cyclic correspondence represents the same board. Choose the
        # orientation with the most horizontal rows at the center.
        matrix, _ = cv2.findHomography(HEX, corners)
        if matrix is None:
            continue
        transform = BoardTransform(matrix)
        errors = np.linalg.norm(transform(HEX) - corners, axis=1)
        if errors.max() > .035 * np.sqrt(area) / scale:
            continue
        directions = transform(HEX) - transform(-HEX)
        angles = np.arctan2(directions[:, 1], directions[:, 0])
        first = np.argmin(abs(angles))
        matrix, _ = cv2.findHomography(HEX, np.roll(corners, -first, axis=0))
        if matrix is not None:
            return matrix, angles[first]
    return None, None


def seam_profiles(gray, matrix, offsets):
    # A printed seam is a narrow dark line between lighter margins. Aggregate
    # along each edge so isolated dark artwork and pieces have little effect.
    points = ALONG[:, :, None] + NORMAL[:, None, None] * offsets[:, None]
    coords = BoardTransform(matrix)(points).astype(np.float32)
    samples = cv2.remap(gray, coords.reshape(-1, len(offsets), 2), None, cv2.INTER_LINEAR)
    samples = samples.reshape(points.shape[:-1]).astype(float)
    return np.median(np.minimum(samples[..., :-2], samples[..., 2:]) - samples[..., 1:-1], axis=1)


def fit_seams(gray, frame):
    # The width of the decorative water varies by edition. Search for the
    # radius that puts the most grid lines on real seams.
    def support(matrix):
        return seam_profiles(gray, matrix, np.array([-.045, 0, .045])).clip(0, 36).mean()

    matrix = max((frame @ np.diag([1/r, 1/r, 1]) for r in np.arange(5., 6.51, .025)), key=support)
    # Linearize the homography at each edge midpoint. Each seam constrains
    # motion only along its normal. Solve for all eight parameters together.
    x, y = MID.T
    u, v = NORMAL.T
    radial = x*u + y*v
    jacobian = np.column_stack((u*x, u*y, u, v*x, v*y, v, -radial*x, -radial*y))
    for radius in (.12, .08, .05, .04):
        offsets = np.linspace(-radius, radius, 17)
        profiles = seam_profiles(gray, matrix, offsets)
        best = np.argmax(profiles, axis=1)
        shifts = offsets[1:-1][best]
        strength = profiles[np.arange(len(best)), best]
        weights = np.clip(strength, 0, 12)[:, None]
        delta = np.linalg.lstsq(jacobian * weights, shifts * weights[:, 0], rcond=None)[0]
        matrix = matrix @ (np.eye(3) + np.append(delta, 0).reshape(3, 3))
    return matrix


def fit_frame(rgb, bounds, orientation):
    frame, angle = blue_frame(rgb, bounds)
    if frame is None:
        return None
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    matrix = fit_seams(gray, frame)
    contrast = seam_profiles(gray, matrix, np.array([-.04, 0, .04]))[:, 0]
    supported = int((contrast >= 6).sum())
    if supported < 24:
        return None
    choices = bool(abs(angle) >= np.deg2rad(24))
    if orientation:
        if not choices:
            raise ValueError("The alternate orientation is available when the Setup rows are nearly tied.")
        matrix[:, :2] = matrix[:, :2] @ rotate(np.eye(2), -np.sign(angle) * np.pi / 3).T
    transform = BoardTransform(matrix @ GRID_TO_UNITS)
    width = np.linalg.norm(transform((2, 6)) - transform((0, 6)))
    if not valid_projection(transform, width, *rgb.shape[:2], full=True, regular_basis=True):
        return None
    return transform, choices, supported


def rectify(rgb, transform):
    return cv2.warpPerspective(rgb, TOP_DOWN.matrix @ transform.inverse().matrix, (960, 840))
