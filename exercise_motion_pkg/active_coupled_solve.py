"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.optimization import active_coupled_solve as _implementation

sys.modules[__name__] = _implementation
