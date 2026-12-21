"""Historical import path. Share module state with the implementation."""
import sys

from .reconstruction import reconstruction_retarget_source as _implementation

sys.modules[__name__] = _implementation
