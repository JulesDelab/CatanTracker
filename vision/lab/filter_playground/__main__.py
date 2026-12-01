"""Compatibility launcher for the consolidated experimental filter page."""

from ...visualizer.__main__ import main

if __name__ == "__main__":
    main(default_port=8766, initial_path="/algorithms#experimental-filters")
