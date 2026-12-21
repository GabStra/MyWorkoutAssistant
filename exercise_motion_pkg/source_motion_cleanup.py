"""Historical import path. Share module state with the implementation."""
import sys

from .reconstruction import source_motion_cleanup as _implementation

sys.modules[__name__] = _implementation
