"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.contacts import regional_foot_contact as _implementation

sys.modules[__name__] = _implementation
