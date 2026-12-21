"""Historical import path. Share module state with the implementation."""
import sys

from .reconstruction import reconstruction_results as _implementation

sys.modules[__name__] = _implementation
