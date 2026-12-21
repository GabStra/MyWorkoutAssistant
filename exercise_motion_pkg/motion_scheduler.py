"""Historical import path. Share module state with the implementation."""
import sys

from .infrastructure import motion_scheduler as _implementation

sys.modules[__name__] = _implementation
