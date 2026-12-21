"""Historical import path. Share module state with the implementation."""
import sys

from .reconstruction import spinepose_reconstruction_correction as _implementation

sys.modules[__name__] = _implementation
