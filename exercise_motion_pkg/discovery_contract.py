"""Historical import path. Share module state with the implementation."""
import sys

from .discovery import discovery_contract as _implementation

sys.modules[__name__] = _implementation
