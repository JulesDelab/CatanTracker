"""Stable board locations and their projection into frames."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np


ROW_WIDTHS = (3, 4, 5, 4, 3)
CORNER_OFFSETS = ((0, -2), (1, -1), (1, 1), (0, 2), (-1, 1), (-1, -1))


@dataclass(frozen=True)
class BoardTransform:
    matrix: np.ndarray

    def __call__(self, points):
        import numpy as np

        matrix = self.matrix
        x, y = np.moveaxis(np.asarray(points), -1, 0)
        divisor = matrix[2, 0] * x + matrix[2, 1] * y + matrix[2, 2]
        return np.stack(((matrix[0, 0] * x + matrix[0, 1] * y + matrix[0, 2]) / divisor,
                         (matrix[1, 0] * x + matrix[1, 1] * y + matrix[1, 2]) / divisor), axis=-1)

    def inverse(self):
        import numpy as np

        return BoardTransform(np.linalg.inv(self.matrix))


def board_grid():
    tiles, vertices, edges = [], set(), set()
    for row, count in enumerate(ROW_WIDTHS):
        for col in range(count):
            x, y = 2 * col - count + 1, 3 * row
            corners = [(x + dx, y + dy) for dx, dy in CORNER_OFFSETS]
            tiles.append((f"T{row + 1}{col + 1}", (x, y)))
            vertices.update(corners)
            edges.update(tuple(sorted(pair)) for pair in zip(corners, corners[1:] + corners[:1]))
    vertices = sorted(vertices, key=lambda point: (point[1], point[0]))
    vertex_ids = {point: f"V{i:02d}" for i, point in enumerate(vertices, 1)}
    edges = sorted(edges, key=lambda pair: sorted(vertex_ids[point] for point in pair))
    return tiles, vertex_ids, edges


def align_board(image, reference, bounds, reference_bounds, centers, *, anchor_scale=1):
    """Align the unchanged terrain away from the tokens and player pieces."""
    import numpy as np

    left, top, right, bottom = bounds
    ref_left, ref_top, ref_right, ref_bottom = reference_bounds
    ref_origin = np.array([ref_left, ref_top])
    origin = np.array([left, top])
    scale = np.array([(right - left) / (ref_right - ref_left), (bottom - top) / (ref_bottom - ref_top)])
    terrain_offsets = np.array([(-19, -4), (17, -8), (-12, 14), (10, 17), (4, -17)]) * anchor_scale
    anchors = (centers[:, None, :] + terrain_offsets).reshape(-1, 2)
    samples = np.rint(anchors).astype(int)
    ref_x, ref_y = samples.T
    if np.any(ref_x < 0) or np.any(ref_x >= reference.shape[1]) or np.any(ref_y < 0) or np.any(ref_y >= reference.shape[0]):
        raise ValueError("Board calibration samples extend beyond the reference image")
    original = reference[ref_y, ref_x]
    relative = anchors - ref_origin

    candidates = []
    # Prefer the supplied framing when several transforms fit equally well.
    for sx in (1, 0.97, 1.03):
        for sy in (1, 0.97, 1.03):
            candidate_scale = scale * (sx, sy)
            initial = relative * candidate_scale + origin
            for dx in (0, -2, 2, -4, 4, -6, 6):
                for dy in (0, -2, 2, -4, 4, -6, 6):
                    transformed = np.rint(initial + (dx, dy)).astype(int)
                    x, y = transformed.T
                    if np.any(x < 0) or np.any(x >= image.shape[1]) or np.any(y < 0) or np.any(y >= image.shape[0]):
                        continue
                    error = float(np.mean(np.abs(image[y, x] - original)))
                    candidates.append((error, candidate_scale, origin + (dx, dy)))
    if not candidates:
        return None, None
    error, scale, origin = min(candidates, key=lambda candidate: candidate[0])
    tx, ty = origin - ref_origin * scale
    return BoardTransform(np.array([[scale[0], 0, tx], [0, scale[1], ty], [0, 0, 1]])), error


def pixel_point(point):
    return [round(float(value), 1) for value in point]


def image_geometry(project, vertices, edges):
    intersections = {vertex_id: pixel_point(project(point)) for point, vertex_id in vertices.items()}
    lines = {}
    for index, (start, end) in enumerate(edges, 1):
        first, last = project(start), project(end)
        lines[f"E{index:02d}"] = {"vertex_ids": [vertices[start], vertices[end]],
                                 "frame_xy": pixel_point((first + last) / 2),
                                 "frame_endpoints": [pixel_point(first), pixel_point(last)]}
    return intersections, lines
