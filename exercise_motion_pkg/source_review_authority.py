"""Historical import path. Share module state with the implementation."""
import sys

from .review import source_review_authority as _implementation

sys.modules[__name__] = _implementation
