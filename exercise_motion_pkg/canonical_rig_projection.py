"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.anatomy import canonical_rig_projection as _implementation

sys.modules[__name__] = _implementation
