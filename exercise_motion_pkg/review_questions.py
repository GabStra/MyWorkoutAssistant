"""Historical import path. Share module state with the implementation."""
import sys

from .caching import review_questions as _implementation

sys.modules[__name__] = _implementation
