"""Frame bases, contact masks and pose identity shared by fitting and stabilization."""
from __future__ import annotations

from exercise_motion_pkg.fitting.anatomy.frame_basis import frame_basis, unit
from exercise_motion_pkg.fitting.contacts.observed_pins import observed_contact_pins
from exercise_motion_pkg.fitting.contacts.pose_identity import pose_digest
from exercise_motion_pkg.fitting.contacts.stance_masks import (
    _stance_intent,
    _fit_scope_state_indices,
    canonical_stance_compatibility,
    model_intent_contact_mask,
    fit_contact_mask_from_pins,
    model_intent_planar_mask,
    stance_contact_residuals,
)


def contact_mask(payload, names, count, *, support_evidence=None):
    if support_evidence is None:
        from exercise_motion_pkg.fitting.contacts.sole_support import materialize_stationary_sole_support
        support_evidence = materialize_stationary_sole_support(payload)
    return observed_contact_pins(names, count, support_evidence)


def fit_contact_mask(payload, names, count, *, support_evidence=None,
                     include_model_intent=True):
    """Materialize missing evidence before combining observed and intent pins."""
    baseline = contact_mask(payload, names, count, support_evidence=support_evidence)
    return fit_contact_mask_from_pins(
        payload, names, count, baseline, support_evidence=support_evidence,
        include_model_intent=include_model_intent)
