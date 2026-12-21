"""Historical import path. Share module state with the implementation."""
import sys

from .source_validation import camera_stability as _implementation

sys.modules[__name__] = _implementation
