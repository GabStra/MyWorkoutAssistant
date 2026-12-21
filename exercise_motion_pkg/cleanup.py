"""Historical import path. Share module state with the implementation."""
import sys

from .reconstruction import cleanup as _implementation

sys.modules[__name__] = _implementation
