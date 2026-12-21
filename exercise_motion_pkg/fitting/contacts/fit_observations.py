"""Compatibility imports for source foot rays, hinge coordinates and projection residuals."""

from exercise_motion_pkg.contracts.articulation_limits import (
    SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO, SUPPORT_ARTICULATION_FIT_WEIGHT,
)
from exercise_motion_pkg.fitting.anatomy.hinge_geometry import (
    body_relative_points, root_relative_acceleration, hinge_coordinates, transported_hinge_dots,
    canonical_stance_heading_target,
)
from exercise_motion_pkg.fitting.contacts.foot_observations import (
    SOURCE_FOOT_RAY_FIT_MARGIN_RADIANS, SOURCE_PROJECTION_FIT_WEIGHT, SOURCE_FOOT_PHASE_FIT_WEIGHT,
    _material_foot_ray_observations, _source_foot_pose_constraint, _source_physical_foot_vectors,
    _source_projection_fit_rows, _source_native_marker_row_values,
    _source_native_marker_vector_fit_rows, _source_projection_point_observations,
    _source_foot_ray_heading_tolerance_radians, _source_foot_ray_hinge_sides,
    _source_foot_ray_observation_values, _source_foot_ray_hinge_row, _source_foot_ray_fit_rows,
    _noise_aware_amplitude_assessment, _source_foot_material_heel_vectors,
    _source_foot_material_heel_vector_rows, _source_foot_material_heel_fit_rows,
    _source_foot_ray_fit_evidence,
)
