"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.contacts import material_region_support as _implementation

sys.modules[__name__] = _implementation
