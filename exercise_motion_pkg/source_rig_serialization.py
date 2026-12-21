"""Historical import path. Share module state with the implementation."""
import sys

from .validation import source_rig_serialization as _implementation

sys.modules[__name__] = _implementation
