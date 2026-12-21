"""Historical import path. Share module state with the implementation."""
import sys

from .contracts import contract_authority as _implementation

sys.modules[__name__] = _implementation
