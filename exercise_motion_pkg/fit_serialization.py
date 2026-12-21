"""JSON-safe diagnostic values shared by fit snapshots and rejected candidates."""
from copy import deepcopy
import math

import numpy as np


def _numeric_array(value):
    """Return a JSON list copy; non-finite entries become None, never defaults."""
    if value is None:
        return None
    array = np.asarray(value, dtype=float)
    if np.isfinite(array).all():
        return array.tolist()
    finite = np.asarray(array, dtype=object)
    finite[~np.isfinite(array)] = None
    return finite.tolist()


def jsonable(value):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, np.generic):
        return jsonable(value.item())
    if isinstance(value, np.ndarray):
        if value.dtype.kind == "b":
            return value.astype(bool).tolist()
        if value.dtype.kind in "iuf":
            return _numeric_array(value)
        return [jsonable(item) for item in value.tolist()]
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if hasattr(value, "tolist"):
        return jsonable(value.tolist())
    return deepcopy(value)
