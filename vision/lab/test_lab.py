"""Compatibility entry point for catalog and runtime regression tests."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from vision.tests.test_catalog_runtime import CatalogTests, RuntimeTests
