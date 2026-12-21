"""Historical import path. Share module state with the implementation."""
import sys

from .validation import positional_range as _implementation

sys.modules[__name__] = _implementation
