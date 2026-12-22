"""Board reference, player palette, and supported observations for one game."""

from collections import Counter
from dataclasses import dataclass, field, replace
from hashlib import sha256

import numpy as np

from ..board.layout.tokens import INVENTORY, NUMBERS
from ..board.pixels import image_pixels
from ..board.registration import MIN_TILES, prepare_reference
from ..board.pieces.roads import reliable_history
from .photo import inspect, inspect_game_frame


STILL_TIME = {"time_basis": "unknown_capture_time; inspection order only"}


@dataclass(frozen=True)
class SetupReference:
    image: bytes = field(repr=False)
    size: list
    layout: dict
    digest: str
    pixels: object = field(init=False, repr=False, compare=False)
    registration: object = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        pixels = image_pixels(self.image)
        object.__setattr__(self, "pixels", pixels)
        object.__setattr__(self, "registration", prepare_reference(pixels, self.layout))


def inventory_check(tiles):
    expected = Counter(dict(zip(NUMBERS, INVENTORY)))
    unreadable = [tile["id"] for tile in tiles if tile.get("number") is None and tile.get("terrain") != "desert"]
    known = Counter(tile["number"] for tile in tiles if tile.get("number") is not None)
    remaining = expected - known
    conflicts = sorted((known - expected).elements())
    inference = {}
    if (not conflicts and sum(tile["terrain"] == "desert" for tile in tiles) == 1
            and sum(remaining.values()) == len(unreadable) and len(remaining) == 1):
        inference = dict.fromkeys(unreadable, next(iter(remaining)))
    return {"unreadable_tiles": unreadable, "excess_numbers": conflicts, "remaining": dict(remaining),
            "inferred_numbers": inference}


def observe_board(previous, board, observation):
    """Merge supported observations while keeping their original time and coordinates."""
    if board["status"] != "reference_snapshot":
        return previous, None
    previous = previous or {}
    last_seen = dict(previous.get("last_seen", {}))
    last_seen.update({key: observation for key, visibility in board["visibility"].items() if visibility == "visible"})
    known = {}
    for kind, key in (("buildings", "vertex_id"), ("roads", "edge_id")):
        pieces = {piece[key]: piece for piece in previous.get(kind, ())}
        pieces.update({piece[key]: {**piece, "last_seen": observation} for piece in board[kind]})
        known[kind] = list(pieces.values())
    robber, change = previous.get("robber"), None
    observed = board["robber"]
    if observed.get("tile_id") is not None:
        if robber and robber["tile_id"] != observed["tile_id"]:
            change = {"from_tile": robber["tile_id"], "to_tile": observed["tile_id"],
                      "last_supported_old": robber["last_seen"], "first_supported_new": observation}
        robber = {**observed, "last_seen": observation}
    return {"observed_at": observation, "last_seen": last_seen, "tiles": board["tiles"],
            "robber": robber, **known}, change


@dataclass(frozen=True)
class Game:
    id: str
    players: int
    reference: SetupReference | None = None
    palette: dict | None = None
    settlement_sizes: dict | None = None
    opening_digest: str | None = None
    last_board: dict | None = None
    sequence: int = 0
    revision_nonce: str = ""
    opening_seen: dict | None = None
    confirmation_frames: int = 2

    @property
    def stage(self):
        if self.palette is not None:
            return "gameplay"
        return "opening" if self.reference is not None else "setup"

    def status(self):
        return {"id": self.id, "players": self.players, "stage": self.stage,
                "colors": list(self.palette["colors"]) if self.palette else [],
                "setup_url": f"/api/game/reference?game={self.id}" if self.reference is not None else None}

    def inspect(self, image, *, weights=None, number_templates=None, orientation=0, observation=None, evidence=None,
                foreground_threshold=28, relative_colors=False):
        observation = observation if observation is not None else {**STILL_TIME, "sequence": self.sequence}

        if self.reference is None:
            result = inspect(image, preset="layout", region="auto", number_templates=number_templates,
                             orientation=orientation, refine_corners=True, relative_colors=relative_colors, evidence=evidence)
            result["observation"] = observation
            layout = result.get("hex_layout", {})
            width, height = result["size"]
            if layout.get("status") != "aligned" or not all(
                0 <= x < width and 0 <= y < height for x, y in layout["intersections"].values()
            ):
                return self, result, "The full board could not be aligned. Choose a clearer overhead Board Setup photo."
            method = b"relative" if relative_colors else b""
            revision = sha256(self.id.encode() + self.revision_nonce.encode() + method + bytes([orientation]) + image).hexdigest()
            reference = SetupReference(image, result["size"], layout, revision)
            layout["inventory"] = inventory_check(layout["tiles"])
            result["reference_revision"] = revision
            quality = reference.registration
            terrain_regions = len({value for value in quality.regions if value.startswith("T")})
            perimeter_samples = int(np.isfinite(quality.perimeter).sum())
            result["setup_reference_quality"] = {"terrain_feature_regions": terrain_regions,
                                                 "perimeter_samples": perimeter_samples,
                                                 "corners": len(quality.corners)}
            if terrain_regions < MIN_TILES or perimeter_samples < 28 or len(quality.corners) < 4:
                return self, result, "Board Setup needs texture on several tiles and a clear view of the land perimeter."
            return replace(self, reference=reference, sequence=self.sequence + 1), result, None

        opening_seen = self.opening_seen.copy() if self.opening_seen is not None and self.palette is None else None
        result = inspect_game_frame(image, self.reference, player_palette=self.palette,
                                    opening_players=self.players if self.palette is None else None,
                                    opening_seen=opening_seen, confirmation_frames=self.confirmation_frames,
                                    settlement_sizes=self.settlement_sizes, weights=weights, evidence=evidence,
                                    foreground_threshold=foreground_threshold)
        board = result["board"]
        result.update(observation=observation, reference_revision=self.reference.digest)
        if board["status"] == "alignment_unavailable":
            result["last_accepted_board"] = self.last_board
            return replace(self, sequence=self.sequence + 1), result, "Alignment unavailable"
        if self.palette is not None:
            past_roads = {(road["edge_id"], road["color"]) for road in (self.last_board or {}).get("roads", ())}
            board["roads"] = reliable_history(board["roads"], past_roads)
            last, change = observe_board(self.last_board, board, observation)
            result.update(last_accepted_board=last, robber_change=change)
            return replace(self, last_board=last, sequence=self.sequence + 1), result, None
        if image == self.reference.image:
            if opening_seen is not None:
                return self, result, None
            return self, result, ("This is the same photo as Board Setup. Choose a separate Opening Complete photo "
                                  "after all opening placements.")
        palette = board.get("player_palette")
        if palette is not None:
            last, _ = observe_board(None, board, observation)
            result["last_accepted_board"] = last
            return replace(self, palette=palette, settlement_sizes=board["settlement_sizes"], last_board=last,
                           opening_digest=sha256(image).hexdigest(), sequence=self.sequence + 1,
                           opening_seen=None), result, None
        evidence = board["opening_evidence"]
        if opening_seen is not None:
            return replace(self, opening_seen=opening_seen, sequence=self.sequence + 1), result, None
        expected = evidence["expected"]
        if evidence["buildings"] != expected or evidence["roads"] != expected:
            return self, result, (f"The opening needs {expected} settlements and {expected} matching roads. "
                                  f"This photo showed {evidence['buildings']} settlement candidates and "
                                  f"{evidence['roads']} road candidates. Try a clear photo after all opening placements.")
        return self, result, "The opening pairs or their colors were unclear. Try a photo with every pair in clear view."
