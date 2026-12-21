"""Historical import path. Share module state with the implementation."""
import sys

from .infrastructure import browser_workers as _implementation

sys.modules[__name__] = _implementation
