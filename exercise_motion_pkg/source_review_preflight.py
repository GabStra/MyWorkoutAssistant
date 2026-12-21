"""Historical import path. Share module state with the implementation."""
import sys

from .orchestration import source_review_preflight as _implementation

sys.modules[__name__] = _implementation
