"""Historical import path. Share module state with the implementation."""
import sys

from .source_validation import kinematic_cut as _implementation

sys.modules[__name__] = _implementation
