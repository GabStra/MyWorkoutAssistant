"""Historical import path. Share module state with the implementation."""
import sys

from .reconstruction import legacy_smpl_compat as _implementation

sys.modules[__name__] = _implementation
