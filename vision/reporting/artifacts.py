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
