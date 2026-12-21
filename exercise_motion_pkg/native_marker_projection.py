"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.anatomy import native_marker_projection as _implementation

sys.modules[__name__] = _implementation
