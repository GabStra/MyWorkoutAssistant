"""Historical import path. Share module state with the implementation."""
import sys

from .reconstruction import video_world_alignment as _implementation

sys.modules[__name__] = _implementation
