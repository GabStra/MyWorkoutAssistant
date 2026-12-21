"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.anatomy import sole_orientation as _implementation

sys.modules[__name__] = _implementation
