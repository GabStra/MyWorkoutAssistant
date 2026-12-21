"""Historical import path. Share module state with the implementation."""
import sys

from .infrastructure import contact_sheet_crop as _implementation

sys.modules[__name__] = _implementation
