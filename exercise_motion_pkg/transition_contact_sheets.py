"""Historical import path. Share module state with the implementation."""
import sys

from .rendering import transition_contact_sheets as _implementation

sys.modules[__name__] = _implementation
