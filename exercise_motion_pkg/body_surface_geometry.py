"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.anatomy import body_surface_geometry as _implementation

sys.modules[__name__] = _implementation
