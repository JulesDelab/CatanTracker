"""Catan annotation choices and the class map frozen into each dataset folder."""

from copy import deepcopy

from ..board.geometry import board_grid
from ..board.layout.terrain import TERRAINS
from ..board.layout.tokens import NUMBERS
from ..board.pieces.palette import PLAYER_COLORS
from .catalog import CLASSES


def _locations():
    tiles, vertices, edges = board_grid()
    return {"intersection": list(vertices.values()), "edge": [f"E{i:02}" for i in range(1, len(edges) + 1)],
            "tile": [name for name, _ in tiles]}


LOCATIONS = _locations()
NUMBERS_TEXT = list(map(str, NUMBERS))
PIECES = ("settlement", "city", "road")
GRID = {"settlement": "intersection", "city": "intersection", "road": "edge",
        "robber": "tile", "number_token": "number"}
ATTRIBUTES = {
    **{target: {"color": list(PLAYER_COLORS), "location": LOCATIONS[GRID[target]]} for target in PIECES},
    "robber": {"location": LOCATIONS["tile"]},
    "terrain_hex": {"terrain": list(TERRAINS), "location": LOCATIONS["tile"]},
    "number_token": {"number": NUMBERS_TEXT, "location": LOCATIONS["tile"]},
    "die": {"face": list(map(str, range(1, 7)))},
    "harbor": {"harbor": ["generic", "brick", "grain", "lumber", "ore", "wool"]},
}

# Keep published definitions available when a new version changes the picker.
V1 = {
    "version": 1,
    "groups": {"Player pieces": list(PIECES), "Robber": ["robber"], "Terrain": ["terrain_hex"],
               "Numbers": ["number_token"], "Dice": ["die"], "Board and tray": ["board", "dice_tray", "harbor"]},
    "targets": [*CLASSES, "board", "dice_tray", "harbor"],
    "grid": GRID,
    "attributes": ATTRIBUTES,
    "pieces": list(PIECES),
}


def dictionary():
    """The picker may grow independently of any previously created dataset."""
    return deepcopy(V1)


def allowed_attributes(config, target):
    """Return only values that apply to this object, e.g. edges for a road."""
    if target not in config["targets"]:
        return {}
    allowed = ATTRIBUTES.get(target, {})
    return {key: [value for value in values if value in allowed[key]]
            for key, values in config["attributes"].items() if key in allowed}


def _subset(values, allowed, name):
    if (not isinstance(values, list) or any(not isinstance(value, str) or value not in allowed for value in values)
            or len(set(values)) != len(values)):
        raise ValueError(f"Choose valid, distinct {name}.")
    return [value for value in allowed if value in values]


def _selection(data, spec):
    if not isinstance(data, dict):
        raise ValueError("Choose what to detect.")
    targets = _subset(data.get("targets"), spec["targets"], "targets")
    if not targets:
        raise ValueError("Choose at least one target.")
    task = data.get("task")
    if task != "boxes" and (not task or any(spec["grid"].get(t) != task for t in targets)):
        raise ValueError("Choose an annotation format compatible with the selected targets.")

    attributes = data.get("attributes", {})
    if not isinstance(attributes, dict):
        raise ValueError("Choose the allowed values for each attribute.")
    choices = {}
    for target in targets:
        for key, values in spec["attributes"].get(target, {}).items():
            if key != "location" or task == "boxes":
                choices.setdefault(key, {}).update(dict.fromkeys(values))
    selected = {}
    for key, values in attributes.items():
        if key not in choices or not values:
            raise ValueError("Choose at least one compatible value per attribute.")
        selected[key] = _subset(values, choices[key], f"{key} values")

    has_pieces = any(target in spec["pieces"] for target in targets)
    helpers = ["location"] if task != "boxes" or has_pieces else []
    if has_pieces:
        helpers.append("type")
        if "color" in selected:
            helpers.append("color")
    suggest = _subset(data.get("suggest", []), helpers, "detection helpers")
    if task != "boxes" and "location" not in suggest:
        suggest.insert(0, "location")
    if suggest and "location" not in suggest:
        raise ValueError("Enable box suggestions before suggesting piece labels.")

    states = ["unknown", "occluded", "out_of_scope"]
    if task == "number":
        classes = selected.setdefault("number", list(spec["attributes"]["number_token"]["number"]))
        states.append("no_token")
    elif task == "boxes":
        classes = targets
        states = []
    else:
        classes = ["absent" if task == "tile" else "empty", *targets]
    return dict(dictionary_version=spec["version"], task=task, targets=targets, attributes=selected,
                suggest=suggest, review_states=states, labels={name: i for i, name in enumerate(classes)})


def freeze(data):
    """Only new datasets receive the current dictionary's ordering and defaults."""
    return _selection(data, dictionary())


def validate_frozen(config):
    """Validate saved values and IDs without regenerating the class order."""
    if not isinstance(config, dict) or type(config.get("dictionary_version")) is not int or config["dictionary_version"] != 1:
        raise ValueError("Unsupported Catan dictionary version.")
    expected = _selection(config, V1)
    labels = config.get("labels")
    if (not isinstance(labels, dict) or labels.keys() != expected["labels"].keys()
            or any(type(value) is not int for value in labels.values())
            or sorted(labels.values()) != list(range(len(labels)))):
        raise ValueError("Invalid dataset label IDs.")
    if any(config.get(key) != expected[key] for key in ("attributes", "suggest", "review_states")):
        raise ValueError("Inconsistent dataset options.")
    return config
