"""Compatibility entry point for the isolated detector process."""
from ..training.detector import main

if __name__ == "__main__":
    raise SystemExit(main())
