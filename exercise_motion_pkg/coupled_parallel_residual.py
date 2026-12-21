"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.optimization import coupled_parallel_residual as _implementation

sys.modules[__name__] = _implementation
