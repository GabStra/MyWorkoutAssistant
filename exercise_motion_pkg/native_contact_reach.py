"""Historical import path. Share module state with the implementation."""
import sys

from .fitting.contacts import native_contact_reach as _implementation

sys.modules[__name__] = _implementation
