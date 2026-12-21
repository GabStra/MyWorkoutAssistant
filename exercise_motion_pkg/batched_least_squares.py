"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.optimization import batched_least_squares as _implementation

sys.modules[__name__] = _implementation
