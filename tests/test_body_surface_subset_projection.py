"""Visible subsets constrain coverage, never the unobserved far edge."""
from copy import deepcopy

import numpy as np
import pytest

from exercise_motion_pkg.material_region_support import source_surface_projection_errors


def test_visible_subset_preserves_hidden_extent_and_checks_withheld_phase():
    contact = {"boundsXZ": [0., 1., 0., 1.], "planeOffsetMeters": .5}
    camera = {"projection": np.array([[1., 0., 0.], [0., 0., 1.]]),
              "offset": np.zeros(2)}
    region = {"polygonNormalizedXY": [[.2, .2], [.4, .2], [.4, .4], [.2, .4]],
              "uncertaintyPixels": 2.,
              "extent": "visible_surface_subset_not_full_footprint"}
    frozen = deepcopy(contact)
    assert not source_surface_projection_errors(
        contact, region, camera, 1., image_height=100).any()
    # Same footprint and camera, new exposure: do not refit to the held-out cue.
    withheld = {**region, "polygonNormalizedXY":
                [[.9, .2], [1.1, .2], [1.1, .4], [.9, .4]]}
    rows = source_surface_projection_errors(
        contact, withheld, camera, 1., image_height=100)
    assert np.max(np.linalg.norm(rows, axis=1)) == pytest.approx(.08)
    assert contact == frozen
    # Omitting subset semantics still enforces the original complete-area rule.
    legacy = {key: value for key, value in region.items() if key != "extent"}
    assert source_surface_projection_errors(
        contact, legacy, camera, 1., image_height=100).any()
    collapsed = {**camera, "projection": np.array([[1., 0., 0.], [0., 0., 0.]])}
    with pytest.raises(ValueError, match="degenerate"):
        source_surface_projection_errors(contact, region, collapsed, 1.)
