"""Historical import path. Share module state with the implementation."""
import sys

from .review import review_consensus as _implementation

sys.modules[__name__] = _implementation
