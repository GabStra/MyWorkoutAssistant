"""Historical import path. Share module state with the implementation."""
import sys

from .orchestration import source_work_receipts as _implementation

sys.modules[__name__] = _implementation
