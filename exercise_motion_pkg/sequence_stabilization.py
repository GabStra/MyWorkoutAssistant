"""Historical import path. Share module state with the implementation."""
import sys

from .validation import sequence_stabilization as _implementation

sys.modules[__name__] = _implementation
