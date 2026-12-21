"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.contacts import native_material_frames as _implementation

sys.modules[__name__] = _implementation
