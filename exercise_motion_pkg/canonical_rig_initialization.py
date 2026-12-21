"""Historical import path. Share module state with the implementation."""
import sys

from .reconstruction import canonical_rig_initialization as _implementation

sys.modules[__name__] = _implementation
