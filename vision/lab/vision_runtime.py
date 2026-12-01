"""Compatibility entry point for the offline runtime CLI."""
if not __package__:
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from vision.training.runtime import main, cli

if __name__ == "__main__":
    cli()
