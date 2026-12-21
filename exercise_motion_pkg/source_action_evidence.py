"""Historical import path. Share module state with the implementation."""
import sys

from .source_validation import source_action_evidence as _implementation

sys.modules[__name__] = _implementation
