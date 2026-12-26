"""The QP solver, in the build that repeats itself: ``from .solver import proxsuite``.

``import proxsuite`` picks an AVX build, whose answer to the same numbers changes in the last digits with where the
heap puts its working arrays. A closed-loop simulation grows that into a different motion, so one input passed on one
run and failed on the next. The baseline build does not do this. Only one build can be loaded in a process.
"""
import sys
from importlib.machinery import PathFinder
from importlib.util import find_spec, module_from_spec

import numpy  # noqa: F401  proxsuite needs it loaded first, for OpenMP

_NAME = "proxsuite_pywrap"


def _load():
    if _NAME in sys.modules:
        return sys.modules[_NAME]
    if "proxsuite" in sys.modules:
        raise ImportError("proxsuite was imported directly; import it from exercise_motion_v2.dynamics.solver")
    spec = PathFinder.find_spec(_NAME, find_spec("proxsuite").submodule_search_locations)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules[_NAME] = module
    return module


proxsuite = _load()
