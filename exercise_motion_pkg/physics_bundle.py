"""Historical import path. Share module state with the implementation."""
import sys

from .publication import physics_bundle as _implementation

sys.modules[__name__] = _implementation
