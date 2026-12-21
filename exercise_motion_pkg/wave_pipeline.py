"""Historical import path. Share module state with the implementation."""
import sys

from .orchestration import wave_pipeline as _implementation

sys.modules[__name__] = _implementation
