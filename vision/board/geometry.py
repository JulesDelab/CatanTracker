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


def pixel_point(point):
    return [round(float(value), 1) for value in point]


def image_geometry(project, vertices, edges, *, serialize=pixel_point):
    intersections = {vertex_id: serialize(project(point)) for point, vertex_id in vertices.items()}
    lines = {}
    for index, (start, end) in enumerate(edges, 1):
        first, last = project(start), project(end)
        lines[f"E{index:02d}"] = {"vertex_ids": [vertices[start], vertices[end]],
                                 "frame_xy": serialize(project(tuple((a + b) / 2 for a, b in zip(start, end)))),
                                 "frame_endpoints": [serialize(first), serialize(last)]}
    return intersections, lines


def grid_geometry(transform):
    """Project the canonical topology without rounding its image coordinates."""
    tiles, vertices, edges = board_grid()
    intersections, lines = image_geometry(transform, vertices, edges, serialize=lambda point: point.tolist())
    projected_tiles = {
        tile_id: {"frame_xy": transform(center).tolist(),
                  "frame_polygon": transform([(center[0] + dx, center[1] + dy)
                                              for dx, dy in CORNER_OFFSETS]).tolist()}
        for tile_id, center in tiles
    }
    return projected_tiles, intersections, lines
