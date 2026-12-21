"""Historical import path. Share module state with the implementation."""
import sys

from .source_validation import source_interval as _implementation

sys.modules[__name__] = _implementation
