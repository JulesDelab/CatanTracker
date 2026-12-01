"""Compatibility import for the original photo inspector."""
import sys
from ..pipelines import photo
sys.modules[__name__] = photo
