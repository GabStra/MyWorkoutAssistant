"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.optimization import cuda_clipping as _implementation

sys.modules[__name__] = _implementation
