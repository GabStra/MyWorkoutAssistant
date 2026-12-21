"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.contacts import source_foot_pitch as _implementation

sys.modules[__name__] = _implementation
