"""Cluster the current board first, then name its groups by relative color."""

from itertools import permutations

import numpy as np

from .terrain import PALETTES, TERRAINS


# Stay outside displaced tokens but inside the pale margins of the artwork.
ANGLES = np.deg2rad(np.arange(0, 360, 60)[:, None, None] + np.linspace(-25, 25, 19)[None, None, :])
GROUP_POINTS = (np.stack((np.cos(ANGLES), np.sin(ANGLES)), axis=-1)
                * np.linspace(.50, .73, 13)[None, :, None, None])
ASSIGNMENTS = np.array(list(permutations(range(len(TERRAINS)))))


def features(rgb):
    # Log ratios cancel exposure. Channel gains add a common offset, removed
    # when comparing groups. Retain some brightness to separate dark forests.
    red, green, blue = np.moveaxis(np.log(np.maximum(rgb, 1)), -1, 0)
    return np.stack((red - green, green - blue, .12 * (red + green + blue)), axis=-1)


def cluster(values, indices):
    """Ward's minimum-variance merges, deterministic for at most 19 tiles."""
    groups = [[int(i)] for i in indices]
    while len(groups) > len(TERRAINS):
        centers = np.array([values[group].mean(axis=0) for group in groups])
        inverse_sizes = 1 / np.array([len(group) for group in groups])
        cost = np.sum((centers[:, None] - centers)**2, axis=-1) / (inverse_sizes[:, None] + inverse_sizes)
        np.fill_diagonal(cost, np.inf)
        first, second = np.unravel_index(cost.argmin(), cost.shape)
        groups[first].extend(groups.pop(second))
    return groups


def standardize(values):
    return (values - values.mean(axis=-2, keepdims=True)) / np.maximum(values.std(axis=-2, keepdims=True), .02)


PROFILES = standardize(features(np.array([[p[t] for t in TERRAINS] for p in PALETTES])).mean(axis=2))


def name_groups(centers):
    # Only the relative arrangement of the six group colors is compared
    # with print profiles. No tile is assigned to satisfy an inventory count.
    delta = standardize(centers) - PROFILES[:, ASSIGNMENTS]
    costs = (delta**2 * (1., 1., .3)).sum(axis=(-2, -1)).min(axis=0)
    best = ASSIGNMENTS[costs.argmin()]
    for i, terrain in enumerate(best):
        margin = costs[ASSIGNMENTS[:, i] != terrain].min() - costs.min()
        separation = np.linalg.norm(np.delete(centers, i, axis=0) - centers[i], axis=1).min()
        yield TERRAINS[terrain] if costs.min() < 6 and margin >= .35 and separation >= .06 else None


def group_colors(rgb, visible):
    readings = [dict(terrain=None, terrain_status="unknown", supporting_sectors=0, color_group=None)
                for _ in rgb]
    usable = visible & (rgb.max(axis=-1) >= 45) & (rgb.min(axis=-1) < 235)
    indices = np.flatnonzero(usable.sum(axis=1) >= 4)
    if len(indices) < len(TERRAINS):
        return readings, []
    samples = features(rgb)
    values = np.zeros((len(rgb), 3))
    for i in indices:
        sectors = samples[i, usable[i]]
        values[i] = .6 * np.median(sectors, axis=0) + .4 * sectors.mean(axis=0)
    groups = cluster(values, indices)
    centers = np.array([values[group].mean(axis=0) for group in groups])
    distances = np.linalg.norm(samples[:, :, None] - centers, axis=-1)
    nearest = distances.argmin(axis=-1)
    summaries = []
    for k, (group, terrain) in enumerate(zip(groups, name_groups(centers))):
        group_id = f"G{k + 1}"
        color = np.median(rgb[group][usable[group]], axis=0).round().astype(int).tolist()
        summaries.append(dict(id=group_id, rgb=color, terrain=terrain, count=len(group)))
        for i in group:
            count = int(np.sum(usable[i] & (nearest[i] == k) & (distances[i, :, k] < .25)))
            readings[i].update(color_group=group_id, supporting_sectors=count)
            if terrain and count >= 4:
                readings[i].update(terrain=terrain, terrain_status="recognized")
    return readings, summaries
