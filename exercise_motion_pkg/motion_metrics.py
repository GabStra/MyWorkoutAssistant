"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.anatomy import motion_metrics as _implementation

sys.modules[__name__] = _implementation
