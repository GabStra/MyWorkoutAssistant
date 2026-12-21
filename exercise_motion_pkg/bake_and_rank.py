"""Historical import path. Share module state with the implementation."""
import sys

from .orchestration import bake_and_rank as _implementation

sys.modules[__name__] = _implementation
