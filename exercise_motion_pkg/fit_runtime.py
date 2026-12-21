"""Historical import path. Share module state with the implementation."""
import sys

from .orchestration import fit_runtime as _implementation

sys.modules[__name__] = _implementation
