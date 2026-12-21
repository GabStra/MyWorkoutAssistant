"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.optimization import coupled_support_objective as _implementation

sys.modules[__name__] = _implementation
