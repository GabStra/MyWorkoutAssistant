"""Historical import path. Share module state with the implementation."""
import sys

from .orchestration import trim_selector as _implementation

sys.modules[__name__] = _implementation
