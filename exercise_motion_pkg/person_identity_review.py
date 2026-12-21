"""Historical import path. Share module state with the implementation."""
import sys

from .review import person_identity_review as _implementation

if __name__ == "__main__":
    _implementation._run_as_script()
else:
    sys.modules[__name__] = _implementation
