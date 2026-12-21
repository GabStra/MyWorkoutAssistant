"""Historical import path. Share module state with the implementation."""
import sys

from .source_validation import body_surface_evidence as _implementation

sys.modules[__name__] = _implementation
