"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.optimization import stationary_loop as _implementation

sys.modules[__name__] = _implementation
