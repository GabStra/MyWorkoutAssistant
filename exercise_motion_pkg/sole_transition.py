"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.contacts import sole_transition as _implementation

sys.modules[__name__] = _implementation
