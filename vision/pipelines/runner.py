"""Run a saved recognition approach on image bytes without an HTTP server."""

from dataclasses import dataclass
from hashlib import sha256
from inspect import signature
import json
from pathlib import Path
import re
from threading import Lock
from time import perf_counter
from types import SimpleNamespace

from ..board.pieces.buildings import template_inputs
from ..labeling.catalog import sha256 as file_hash
from ..paths import DATA_ROOT, DEFAULTS_ROOT
from ..reporting.artifacts import input_hashes, pipeline_version, write_json
from . import photo
from .game import Game
from .snapshot import read_snapshot


DEFINITIONS = DEFAULTS_ROOT / "pipelines"
CUSTOM_DEFINITIONS = DATA_ROOT / "settings" / "pipelines"
SAVE_LOCK = Lock()
SNAPSHOT_DEFAULTS = dict(
    board=None, tray=None, locate_board=False, locate_tray=False, read_pieces=False, read_hexes=False,
    legacy_piece_colors=False, building_templates=None, weights=None,
    size=640, device="cpu", confidence=.25,
)
PHOTO_DEFAULTS = {key: parameter.default for key, parameter in signature(photo.inspect).parameters.items()
                  if key not in {"image", "evidence", "orientation", "refine_corners"} and parameter.default is not parameter.empty}
PHOTO_DEFAULTS.update(preset="read", region="auto")
PATH_OPTIONS = {"building_templates", "weights"}
RETIRED_INPUTS = {"calibration", "calibration_path", "review", "review_path", "player_palette",
                  "opening_players", "learn_player_colors", "player_colors",
                  "history_frame", "history_frames", "history_paths"}
RETIRED_STAGES = {"align_reference", "apply_exact_image_review", "compare_review",
                  "align_setup", "compare_opening"}
KEEP_BINDING = object()


@dataclass(frozen=True)
class FrameRun:
    result: dict
    evidence: dict
    context: object
    provenance: dict
    issue: str | None = None
    processing_ms: float | None = None


def definition_files(root, name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
        raise ValueError("Use a pipeline ID with lowercase letters, digits and hyphens.")
    roots = (root, CUSTOM_DEFINITIONS) if root == DEFINITIONS else (root,)
    return {int(path.stem[1:]): path for folder in roots for path in (folder / name).glob("v*.json")
            if re.fullmatch(r"v[1-9][0-9]*", path.stem)}


def load_definition(pipeline, root=DEFINITIONS):
    name, _, version = pipeline.partition("@")
    files = definition_files(root, name)
    if not files or (version and not re.fullmatch(r"[1-9][0-9]*", version)):
        raise ValueError(f"Unknown pipeline: {pipeline}")
    version = int(version) if version else max(files)
    if version not in files:
        raise ValueError(f"Unknown pipeline version: {pipeline}")
    definition = json.loads(files[version].read_text(encoding="utf-8"))
    if (definition["id"], definition["version"]) != (name, version):
        raise ValueError("Pipeline definition identity does not match its path.")
    return definition


def definitions(root=DEFINITIONS):
    roots = (root, CUSTOM_DEFINITIONS) if root == DEFINITIONS else (root,)
    names = {folder.name for base in roots if base.is_dir() for folder in base.iterdir() if folder.is_dir()}
    return [load_definition(f"{name}@{version}", root)
            for name in sorted(names) for version in sorted(definition_files(root, name))]


def is_executable(definition):
    if (RETIRED_INPUTS.intersection(definition["required_inputs"])
            or RETIRED_INPUTS.intersection(definition["options"])
            or RETIRED_STAGES.intersection(definition["stages"])):
        return False
    reader = definition["reader"]
    return reader == "snapshot.read_snapshot" or (
        reader in {"photo.inspect", "game.Game.inspect"} and definition.get("result_schema_version") == 2)


def require_executable(definition):
    if not is_executable(definition):
        raise ValueError("This pipeline is historical. Select a current pipeline and source.")


def save_definition(root, source, pipeline_id, name, options, *, checkpoint=KEEP_BINDING):
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise ValueError("Enter a name of up to 100 characters.")
    with SAVE_LOCK:
        source = load_definition(source, root)
        require_executable(source)
        files = definition_files(root, pipeline_id)
        if files and pipeline_id != source["id"]:
            raise ValueError("Choose an unused ID for a duplicate.")
        # Only serialize options the editor supports. Inputs are supplied separately at run time.
        choices = {
            "photo.inspect": {"preset": ("find", "layout", "read"), "region": ("auto", "full"),
                              "legacy_piece_colors": (False, True), "find_tray": (False, True)},
            "game.Game.inspect": {"players": (3, 4)},
            "snapshot.read_snapshot": {key: (False, True) for key in
                ("locate_board", "locate_tray", "read_pieces", "read_hexes", "legacy_piece_colors")},
        }[source["reader"]]
        for key, value in options.items():
            if key not in choices or not any(type(value) is type(item) and value == item for item in choices[key]):
                raise ValueError(f"Unsupported saved option: {key}")
        version = max(files, default=0) + 1
        saved = {**source, "id": pipeline_id, "version": version, "name": name.strip(),
                 "options": {**source["options"], **options},
                 "derived_from": f"{source['id']}@{source['version']}"}
        if checkpoint is not KEEP_BINDING and (binding := source.get("model_binding")):
            saved["model_binding"] = {key: value for key, value in binding.items()
                                      if key not in {"checkpoint", "checkpoint_sha256"}}
            if checkpoint is not None:
                checkpoint = Path(checkpoint).resolve(strict=True)
                saved["model_binding"].update(checkpoint=str(checkpoint), checkpoint_sha256=file_hash(checkpoint))
        destination = CUSTOM_DEFINITIONS if root == DEFINITIONS else root
        write_json(destination / pipeline_id / f"v{version}.json", saved)
        return saved


def options_for(definition, options):
    require_executable(definition)
    reader = definition["reader"]
    if reader == "photo.inspect":
        defaults = PHOTO_DEFAULTS
    elif reader == "snapshot.read_snapshot":
        defaults = SNAPSHOT_DEFAULTS
    elif reader == "game.Game.inspect":
        defaults = dict(players=4, weights=None, number_templates=None, orientation=0, foreground_threshold=28,
                        relative_colors=False)
    else:
        raise ValueError(f"Unsupported reader: {reader}")
    effective = {**defaults, **definition["options"], **(options or {})}
    binding = definition.get("model_binding") or {}
    if "weights" not in (options or {}) and binding.get("checkpoint"):
        effective["weights"] = Path(binding["checkpoint"])
    if unknown := effective.keys() - defaults.keys():
        raise ValueError(f"Unsupported pipeline options: {', '.join(sorted(unknown))}")
    if isinstance(effective.get("number_templates"), str):
        effective["number_templates"] = Path(effective["number_templates"])
    for key in effective.keys() & PATH_OPTIONS:
        if effective[key] is not None:
            effective[key] = Path(effective[key])
    return effective


def check_checkpoint(definition, effective):
    binding = definition.get("model_binding") or {}
    if effective.get("weights") is not None and str(effective["weights"]) == binding.get("checkpoint"):
        if file_hash(effective["weights"]) != binding.get("checkpoint_sha256"):
            raise ValueError("The saved checkpoint changed. Save a new pipeline version to use it.")


def identity(value):
    if value is None:
        return None
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def number_bank(value):
    if isinstance(value, Path):
        from ..board.layout.setup import load_templates

        return load_templates(value)
    return value


def option_provenance(key, value):
    if isinstance(value, Path):
        return str(value.resolve())
    if key == "number_templates" and value is not None:
        import numpy as np

        digest = sha256()
        for number, masks in sorted(value.items()):
            digest.update(f"{number}:{len(masks)}:".encode("ascii"))
            for mask in masks:
                pixels = np.asarray(mask, dtype=np.uint8)
                digest.update(f"{pixels.shape}:".encode("ascii"))
                digest.update(pixels.tobytes())
        return {"sha256": digest.hexdigest(), "numbers": sorted(value)}
    return value


def provenance_for(definition, image, effective, before, after):
    paths = [value for value in effective.values() if isinstance(value, Path) and value.is_file()]
    if templates := effective.get("building_templates"):
        paths.extend(template_inputs(templates))
    reference = (before.reference or after.reference) if isinstance(before, Game) else None
    before_palette = before.palette if isinstance(before, Game) else None
    after_palette = after.palette if isinstance(after, Game) else None
    weights = effective.get("weights")
    files = input_hashes(paths)
    return {
        "pipeline": {key: definition[key] for key in ("id", "version", "name", "reader", "stages")},
        "result_schema_version": definition.get("result_schema_version", 1),
        "definition_sha256": identity(definition), "implementation": pipeline_version(),
        "options": {key: option_provenance(key, value) for key, value in effective.items()},
        "image_sha256": sha256(image).hexdigest(), "files": files,
        "reference_sha256": sha256(reference.image).hexdigest() if reference else None,
        "reference_revision": reference.digest if reference else None,
        "reference_layout_sha256": identity(reference.layout) if reference else None,
        "context_id": before.id if isinstance(before, Game) else None,
        "opening_sha256": before.opening_digest if isinstance(before, Game) else None,
        "settlement_sizes_sha256": identity(before.settlement_sizes) if isinstance(before, Game) else None,
        "palette_sha256": identity(before_palette),
        "resulting_palette_sha256": identity(after_palette),
        "checkpoint_sha256": next((item["sha256"] for item in files
                                  if weights and item["path"] == str(weights.resolve())), None),
    }


def run_frame(pipeline, image_bytes, *, context=None, diagnostics=True, options=None,
              definitions_root=DEFINITIONS, observation=None):
    """Return recognition, raw diagnostic masks, context and reproducibility metadata."""
    definition = load_definition(pipeline, definitions_root) if isinstance(pipeline, str) else pipeline
    reader = definition["reader"]
    effective = options_for(definition, options)
    started = perf_counter()
    evidence = {}
    issue = None
    starting_context = context
    if reader == "photo.inspect":
        check_checkpoint(definition, effective)
        photo_options = {**effective, "number_templates": number_bank(effective["number_templates"])}
        result = photo.inspect(image_bytes, **photo_options, evidence=evidence if diagnostics else False)
    elif reader == "game.Game.inspect":
        threshold = effective["foreground_threshold"]
        if type(threshold) is not int or not 1 <= threshold <= 255:
            raise ValueError("Choose a foreground threshold from 1 to 255.")
        if type(effective["players"]) is not int or effective["players"] not in (3, 4):
            raise ValueError("Choose three or four players.")
        if context is None:
            context = Game("headless", effective["players"])
        if not isinstance(context, Game):
            raise ValueError("A photo-game pipeline requires Game context.")
        if type(context.players) is not int or context.players not in (3, 4):
            raise ValueError("Choose three or four players.")
        effective["players"] = context.players
        if context.stage != "gameplay":
            effective["weights"] = None
        if context.stage != "setup":
            effective["number_templates"] = None
            effective["orientation"] = context.reference.layout["orientation"]
        check_checkpoint(definition, effective)
        starting_context = context
        context, result, issue = context.inspect(
            image_bytes, weights=effective["weights"], relative_colors=effective["relative_colors"],
            number_templates=number_bank(effective["number_templates"]), orientation=effective["orientation"],
            observation=observation, evidence=evidence if diagnostics else False, foreground_threshold=threshold)
    else:
        check_checkpoint(definition, effective)
        result = read_snapshot(image_bytes, SimpleNamespace(**effective),
                               evidence=evidence if diagnostics else None)
    if "result_schema_version" in definition:
        result["schema_version"] = definition["result_schema_version"]
    elapsed_ms = round((perf_counter() - started) * 1000, 1)
    return FrameRun(result, evidence, context,
                    provenance_for(definition, image_bytes, effective, starting_context, context), issue, elapsed_ms)
