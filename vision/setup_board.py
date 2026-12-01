"""Build number templates or resolve pregame board calibration."""

from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


from vision.board.layout.setup import main


if __name__ == "__main__":
    raise SystemExit(main())
