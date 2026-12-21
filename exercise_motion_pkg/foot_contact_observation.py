"""Historical import path. Share module state with the implementation."""
import sys

from .source_validation import foot_contact_observation as _implementation

sys.modules[__name__] = _implementation
