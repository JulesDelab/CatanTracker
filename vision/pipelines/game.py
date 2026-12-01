"""One active photo-based game in the local vision inspector."""

from dataclasses import dataclass, replace
from hashlib import sha256

from .photo import inspect, inspect_game_frame


@dataclass(frozen=True)
class SetupReference:
    image: bytes
    size: list
    layout: dict
    digest: str


@dataclass(frozen=True)
class Game:
    id: str
    players: int
    reference: SetupReference | None = None
    palette: dict | None = None
    settlement_sizes: dict | None = None
    opening_digest: str | None = None

    @property
    def stage(self):
        if self.palette is not None:
            return "gameplay"
        return "opening" if self.reference is not None else "setup"

    def status(self):
        return {"id": self.id, "players": self.players, "stage": self.stage,
                "colors": list(self.palette["colors"]) if self.palette else [],
                "setup_url": f"/api/game/reference?game={self.id}" if self.reference is not None else None}

    def inspect(self, image, *, weights=None, number_templates=None, evidence=None):
        if self.reference is None:
            result = inspect(image, preset="layout", region="auto", number_templates=number_templates, evidence=evidence)
            layout = result.get("hex_layout", {})
            width, height = result["size"]
            if layout.get("status") != "aligned" or not all(
                0 <= x < width and 0 <= y < height for x, y in layout["intersections"].values()
            ):
                return self, result, "The full board could not be aligned. Upload a clearer overhead setup photo."
            reference = SetupReference(image, result["size"], layout, sha256(self.id.encode() + image).hexdigest())
            return replace(self, reference=reference), result, None

        result = inspect_game_frame(image, self.reference, player_palette=self.palette,
                                    opening_players=self.players if self.palette is None else None,
                                    settlement_sizes=self.settlement_sizes, weights=weights, evidence=evidence)
        board = result["board"]
        if board["status"] == "unmatched_reference":
            return self, result, "This photo did not align with the setup photo. Show the same tile layout in a clear overhead view."
        if self.palette is not None:
            return self, result, None
        if image == self.reference.image:
            return self, result, ("This is the same photo as your setup reference. Use a photo of the empty board for setup "
                                  "and a separate photo after all opening placements.")
        palette = board.get("player_palette")
        if palette is not None:
            return replace(self, palette=palette, settlement_sizes=board["settlement_sizes"],
                           opening_digest=sha256(image).hexdigest()), result, None
        evidence = board["opening_evidence"]
        expected = evidence["expected"]
        if evidence["buildings"] != expected or evidence["roads"] != expected:
            return self, result, (f"The opening needs {expected} settlements and {expected} matching roads. "
                                  f"This photo showed {evidence['buildings']} settlement candidates and "
                                  f"{evidence['roads']} road candidates. Try a clear photo after all opening placements.")
        return self, result, "The opening pairs or their colors were unclear. Try a photo with every pair in clear view."
