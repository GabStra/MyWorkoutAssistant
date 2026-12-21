"""Historical import path. Share module state with the implementation."""
import sys

from .review import visual_evidence as _implementation

sys.modules[__name__] = _implementation
