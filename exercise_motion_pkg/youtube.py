"""Historical import path. Share module state with the implementation."""
import sys

from .orchestration import youtube as _implementation

sys.modules[__name__] = _implementation
