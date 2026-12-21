"""Historical import path. Share module state with the implementation."""
import sys

from .infrastructure import shared_llama_server as _implementation

sys.modules[__name__] = _implementation
