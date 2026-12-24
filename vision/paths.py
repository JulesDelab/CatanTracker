"""Repository locations for bundled and local vision data."""

from pathlib import Path


VISION_ROOT = Path(__file__).resolve().parent
DATA_ROOT = VISION_ROOT / "data"
DEFAULTS_ROOT = DATA_ROOT / "defaults"
