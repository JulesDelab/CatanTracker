"""Provenance and safe replacement of generated vision outputs."""

from hashlib import sha256
from contextlib import contextmanager
import json
import os
from pathlib import Path
from shutil import rmtree
from tempfile import NamedTemporaryFile
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
REPORT_VERSION = 1


def pipeline_version():
    files = list(ROOT.glob("*.py"))
    files.extend((ROOT / "board").rglob("*.py"))
    for package in ("frame", "reporting", "pipelines", "training"):
        files.extend(path for path in (ROOT / package).glob("*.py") if not path.name.startswith("test_"))
    digest = sha256()
    for path in sorted(files):
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16]


def input_hashes(paths):
    return [{"path": str(path.resolve()), "sha256": sha256(path.read_bytes()).hexdigest()}
            for path in dict.fromkeys(path.resolve() for path in paths)]


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_json(path, data):
    atomic_write(path, (json.dumps(data, indent=2) + "\n").encode("utf-8"))


@contextmanager
def scratch_directory(parent, prefix):
    # Inherit the local project ACL instead of asking Windows for a private
    # temporary-directory ACL, which may exclude a restricted process.
    parent = parent.resolve(strict=True)
    directory = parent / f"{prefix}{uuid4().hex}"
    directory.mkdir()
    try:
        yield directory
    finally:
        if directory.is_symlink() or directory.resolve() != directory:
            raise ValueError("Scratch directory was redirected")
        rmtree(directory)


@contextmanager
def exclusive_refresh(path):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.close(fd)
        yield
    finally:
        path.unlink()


def prune_setup_reference(output, previous, current):
    """Remove a superseded managed empty-frame copy, leaving authored inputs alone."""
    root = ROOT / "runs"
    if (not previous or previous.get("setup_locked") is not True or root.is_symlink()
            or not output.resolve().is_relative_to(root.resolve())):
        return
    name = previous.get("reference_image")
    digest = previous.get("empty_reference_sha256")
    if not isinstance(name, str) or not isinstance(digest, str) or Path(name).name != name:
        return
    file = output.parent / name
    if (file == current or file.is_symlink() or not file.is_file()
            or file.suffix not in (".png", ".jpg", ".jpeg")
            or file.stem != f"{output.stem}.empty-{digest[:16]}"):
        return
    if sha256(file.read_bytes()).hexdigest() == digest:
        file.unlink()


def publish_run_set(staging, destination, runs_root, expected, legacy=()):
    """Replace only known generated files after a complete run has been staged."""
    all_names = set(expected) | set(legacy) | {"manifest.json"}
    if any(Path(name).name != name or name in ("", ".", "..") for name in all_names):
        raise ValueError("Managed run files must have simple names")
    if (destination.is_symlink() or destination.parent.resolve() != runs_root.resolve()
            or destination.resolve() != runs_root.resolve() / destination.name):
        raise ValueError("Managed run set must be directly inside the runs directory")
    if any(not (staging / name).is_file() or (staging / name).is_symlink() for name in expected):
        raise ValueError("Replacement run set is incomplete")
    manifest = {"report_version": REPORT_VERSION, "pipeline_version": pipeline_version(), "files": sorted(expected)}
    write_json(staging / "manifest.json", manifest)
    with exclusive_refresh(runs_root / f".{destination.name}.lock"):
        replace_run_set(staging, destination, runs_root, expected, legacy, all_names)


def replace_run_set(staging, destination, runs_root, expected, legacy, all_names):
    destination.mkdir(exist_ok=True)
    previous = destination / "manifest.json"
    if previous.exists():
        if previous.is_symlink():
            raise ValueError("Managed run manifest cannot be a symlink")
        stale = set(json.loads(previous.read_text(encoding="utf-8"))["files"]) & all_names
    else:
        stale = set(legacy)
    replacing = set(expected) | stale | {"manifest.json"}
    for name in replacing:
        existing = destination / name
        if existing.is_symlink() or (existing.exists() and not existing.is_file()):
            raise ValueError(f"Unexpected managed run path {existing}")

    backup = runs_root.resolve(strict=True) / f".previous-{uuid4().hex}"
    backup.mkdir()
    moved, installed = [], []
    try:
        for name in sorted(replacing):
            if (destination / name).exists():
                os.replace(destination / name, backup / name)
                moved.append(name)
        for name in [*sorted(expected), "manifest.json"]:
            os.replace(staging / name, destination / name)
            installed.append(name)
    except OSError:
        try:
            for name in reversed(installed):
                os.replace(destination / name, staging / name)
            for name in reversed(moved):
                os.replace(backup / name, destination / name)
        except OSError as error:
            raise OSError(f"Could not restore previous outputs. Recovery files are in {backup}") from error
        backup.rmdir()
        raise
    for name in moved:
        (backup / name).unlink()
    backup.rmdir()
