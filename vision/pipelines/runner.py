"""Run a saved recognition approach on image bytes without an HTTP server."""

from dataclasses import dataclass
from hashlib import sha256
from inspect import signature
import json
from pathlib import Path
import re
from threading import Lock
from types import SimpleNamespace

from ..board.pieces.buildings import template_inputs
from ..dataset.catalog import sha256 as file_hash
from ..reporting.artifacts import input_hashes, pipeline_version, write_json
from . import photo
from .game import Game
from .snapshot import read_snapshot


DEFINITIONS = Path(__file__).with_name("definitions")
SAVE_LOCK = Lock()
SNAPSHOT_DEFAULTS = dict(
    board=None, tray=None, locate_board=False, locate_tray=False, read_pieces=False, read_hexes=False,
    calibration=None, legacy_piece_colors=False, building_templates=None, review=None, weights=None,
    size=640, device="cpu", confidence=.25, learn_player_colors=None,
)
PHOTO_DEFAULTS = {key: parameter.default for key, parameter in signature(photo.inspect).parameters.items()
                  if key not in {"image", "evidence"} and parameter.default is not parameter.empty}
PHOTO_DEFAULTS.update(preset="read", region="auto")
PATH_OPTIONS = {"calibration", "review", "review_path", "building_templates", "weights"}
KEEP_BINDING = object()


@dataclass(frozen=True)
class FrameRun:
    result: dict
    evidence: dict
    context: object
    provenance: dict
    issue: str | None = None


def definition_files(root, name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
        raise ValueError("Use a pipeline ID with lowercase letters, digits and hyphens.")
    return {int(path.stem[1:]): path for path in (root / name).glob("v*.json")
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
    return [load_definition(f"{folder.name}@{version}", root)
            for folder in sorted(root.iterdir()) if folder.is_dir()
            for version in sorted(definition_files(root, folder.name))]


def save_definition(root, source, pipeline_id, name, options, *, checkpoint=KEEP_BINDING):
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise ValueError("Enter a name of up to 100 characters.")
    with SAVE_LOCK:
        source = load_definition(source, root)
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
        write_json(root / pipeline_id / f"v{version}.json", saved)
        return saved


def options_for(definition, options):
    reader = definition["reader"]
    if reader == "photo.inspect":
        defaults = PHOTO_DEFAULTS
    elif reader == "snapshot.read_snapshot":
        defaults = SNAPSHOT_DEFAULTS
    elif reader == "game.Game.inspect":
        defaults = dict(players=4, weights=None, number_templates=None)
    else:
        raise ValueError(f"Unsupported reader: {reader}")
    effective = {**defaults, **definition["options"], **(options or {})}
    binding = definition.get("model_binding") or {}
    if "weights" not in (options or {}) and binding.get("checkpoint"):
        effective["weights"] = Path(binding["checkpoint"])
    if unknown := effective.keys() - defaults.keys():
        raise ValueError(f"Unsupported pipeline options: {', '.join(sorted(unknown))}")
    for key in effective.keys() & PATH_OPTIONS:
        if effective[key] is not None:
            effective[key] = Path(effective[key])
    if "calibration" in definition["required_inputs"] and effective["calibration"] is None:
        raise ValueError("This pipeline requires a calibration file.")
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


def provenance_for(definition, image, effective, before, after, history_paths, history_frames):
    paths = [value for value in effective.values() if isinstance(value, Path) and value.is_file()]
    if calibration := effective.get("calibration"):
        calibration_doc = json.loads(calibration.read_text(encoding="utf-8"))
        paths.append(calibration.parent / calibration_doc["reference_image"])
    if templates := effective.get("building_templates"):
        paths.extend(template_inputs(templates))
    reference = before.reference if isinstance(before, Game) else None
    before_palette = before.palette if isinstance(before, Game) else before
    after_palette = after.palette if isinstance(after, Game) else after
    weights = effective.get("weights")
    files = input_hashes([*paths, *history_paths])
    return {
        "pipeline": {key: definition[key] for key in ("id", "version", "name", "reader", "stages")},
        "definition_sha256": identity(definition), "implementation": pipeline_version(),
        "options": {key: str(value.resolve()) if isinstance(value, Path) else value
                    for key, value in effective.items()},
        "image_sha256": sha256(image).hexdigest(), "files": files,
        "reference_sha256": sha256(reference.image).hexdigest() if reference else None,
        "reference_layout_sha256": identity(reference.layout) if reference else None,
        "context_id": before.id if isinstance(before, Game) else None,
        "opening_sha256": before.opening_digest if isinstance(before, Game) else None,
        "settlement_sizes_sha256": identity(before.settlement_sizes) if isinstance(before, Game) else None,
        "palette_sha256": identity(before_palette or effective.get("player_palette")),
        "resulting_palette_sha256": identity(after_palette),
        "history_sha256": [sha256(frame).hexdigest() for frame in history_frames],
        "checkpoint_sha256": next((item["sha256"] for item in files
                                  if weights and item["path"] == str(weights.resolve())), None),
    }


def run_frame(pipeline, image_bytes, *, context=None, diagnostics=True, options=None,
              definitions_root=DEFINITIONS, history_paths=()):
    """Return recognition, raw diagnostic masks, context and reproducibility metadata."""
    definition = load_definition(pipeline, definitions_root) if isinstance(pipeline, str) else pipeline
    reader = definition["reader"]
    effective = options_for(definition, options)
    evidence = {}
    issue = None
    starting_context = context
    history_paths = tuple(map(Path, history_paths))
    history_frames = tuple(path.read_bytes() for path in history_paths)
    if reader == "photo.inspect":
        if effective["player_palette"] is None:
            effective["player_palette"] = context
        check_checkpoint(definition, effective)
        result = photo.inspect(image_bytes, **effective, evidence=evidence if diagnostics else False)
        context = result.get("board", {}).get("player_palette") or context
    elif reader == "game.Game.inspect":
        if effective["players"] not in (3, 4):
            raise ValueError("Choose three or four players.")
        if context is None:
            context = Game("headless", effective["players"])
        if not isinstance(context, Game):
            raise ValueError("A photo-game pipeline requires Game context.")
        effective["players"] = context.players
        if context.stage != "gameplay":
            effective["weights"] = None
        if context.stage != "setup":
            effective["number_templates"] = None
        check_checkpoint(definition, effective)
        starting_context = context
        context, result, issue = context.inspect(
            image_bytes, weights=effective["weights"],
            number_templates=effective["number_templates"], evidence=evidence if diagnostics else False)
    else:
        check_checkpoint(definition, effective)
        result, context = read_snapshot(image_bytes, SimpleNamespace(**effective), palette=context,
                                        history_frames=history_frames, evidence=evidence if diagnostics else None)
    return FrameRun(result, evidence, context,
                    provenance_for(definition, image_bytes, effective, starting_context, context,
                                   history_paths, history_frames), issue)
