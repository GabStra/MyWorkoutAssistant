"""Historical import path. Share module state with the implementation."""
import sys

from .infrastructure import clef_systemone as _implementation

sys.modules[__name__] = _implementation
