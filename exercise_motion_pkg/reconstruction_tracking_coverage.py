"""Historical import path. Share module state with the implementation."""
import sys

from .source_validation import reconstruction_tracking_coverage as _implementation

sys.modules[__name__] = _implementation
