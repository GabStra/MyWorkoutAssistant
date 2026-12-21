"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.recovery import structural_refinement as _implementation

sys.modules[__name__] = _implementation
