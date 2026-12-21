"""Historical import path. Share module state with the implementation."""
import sys

from .contracts import target_motion as _implementation

sys.modules[__name__] = _implementation
