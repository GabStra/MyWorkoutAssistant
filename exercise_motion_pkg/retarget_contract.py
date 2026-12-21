"""Historical import path. Share module state with the implementation."""
import sys

from .contracts import retarget_contract as _implementation

sys.modules[__name__] = _implementation
