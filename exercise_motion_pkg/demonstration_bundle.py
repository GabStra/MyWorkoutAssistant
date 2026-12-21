"""Historical import path. Share module state with the implementation."""
import sys

from .publication import demonstration_bundle as _implementation

sys.modules[__name__] = _implementation
