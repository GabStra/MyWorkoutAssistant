"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.contacts import material_floor as _implementation

sys.modules[__name__] = _implementation
