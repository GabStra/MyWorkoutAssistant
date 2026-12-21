"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.optimization import projected_trajectory_fit as _implementation

sys.modules[__name__] = _implementation
