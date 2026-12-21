"""Historical import path. Share module state with the implementation."""
import sys

from .caching import source_frame_cache as _implementation

sys.modules[__name__] = _implementation
