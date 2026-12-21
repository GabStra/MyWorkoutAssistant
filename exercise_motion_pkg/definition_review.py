"""Historical import path. Share module state with the implementation."""
import sys

from .review import definition_review as _implementation

sys.modules[__name__] = _implementation
