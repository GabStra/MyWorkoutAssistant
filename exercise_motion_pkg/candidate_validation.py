"""Historical import path. Share module state with the implementation."""
import sys

from .validation import candidate_validation as _implementation

sys.modules[__name__] = _implementation
