"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.optimization import fit_serialization as _implementation

sys.modules[__name__] = _implementation
