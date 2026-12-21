"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.optimization import material_phase_playback as _implementation

sys.modules[__name__] = _implementation
