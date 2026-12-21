"""Canonical solver input and immutable fit output digests."""
from __future__ import annotations

import hashlib
import json


def canonical_solver_input_digest(payload):
    """Canonical digest of the exact payload handed to the solver.

    The producer/capture boundary recomputes this from the actual solver input
    so a report cannot be bound to a different, merely asserted, digest string.
    """
    if not isinstance(payload, dict):
        return None
    try:
        encoded = json.dumps(
            payload, sort_keys=True, separators=(',', ':')).encode('utf-8')
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(encoded).hexdigest()


def immutable_fit_output_digest(payload):
    """Hash the validated artifact independently of its report and lineage envelope."""
    return canonical_solver_input_digest({
        key: value for key, value in payload.items()
        if key not in ('controlledMotionFit', 'artifactState')
    })


def _immutable_output_binding_matches(payload, report):
    binding = report.get('immutableValidationBinding')
    if binding is None:
        return report.get('validationOnly') is not True
    return (
        isinstance(binding, dict)
        and _solver_digest_text(binding.get('artifactDigest'))
        and binding['artifactDigest'] == immutable_fit_output_digest(payload)
    )


def _solver_digest_text(value):
    return bool(
        isinstance(value, str)
        and len(value) == 64
        and all(character in '0123456789abcdef' for character in value.lower())
    )
