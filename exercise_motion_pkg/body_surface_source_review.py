"""Historical import path. Share module state with the implementation."""
import sys

from .review import body_surface_source_review as _implementation

sys.modules[__name__] = _implementation
