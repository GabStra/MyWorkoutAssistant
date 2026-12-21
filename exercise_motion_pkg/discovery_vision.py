"""Historical import path. Share module state with the implementation."""
import sys

from .discovery import discovery_vision as _implementation

sys.modules[__name__] = _implementation
