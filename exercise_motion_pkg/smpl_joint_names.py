"""Historical import path. Share module state with the implementation."""
import sys

from .contracts import smpl_joint_names as _implementation

sys.modules[__name__] = _implementation
