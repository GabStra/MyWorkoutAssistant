"""Historical import path. Share module state with the implementation."""
import sys

from .reconstruction import yolo_track_stabilize as _implementation

sys.modules[__name__] = _implementation
