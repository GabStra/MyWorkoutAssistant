"""Historical import path. Share module state with the implementation."""
import sys

from .caching import video_utils as _implementation

sys.modules[__name__] = _implementation
