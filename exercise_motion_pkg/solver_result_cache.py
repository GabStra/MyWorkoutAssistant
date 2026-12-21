"""Historical import path. Share module state with the implementation."""
import sys

from .caching import solver_result_cache as _implementation

sys.modules[__name__] = _implementation
