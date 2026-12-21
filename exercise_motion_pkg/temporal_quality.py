"""Historical import path. Share module state with the implementation."""
import sys

from .validation import temporal_quality as _implementation

sys.modules[__name__] = _implementation
