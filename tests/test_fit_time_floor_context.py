import copy

import pytest

from exercise_motion_pkg.controlled_motion import validate_fit_time_floor_context


@pytest.fixture
def bound_context():
    digest = 'a' * 64
    context = {
        'solverInputDigest': digest,
        'renderFloorY': -0.773730732522423,
        'renderFloorSource': 'inferred_ground_contact_material_scene_gauge',
        'renderFloorProvenance': {
            'authority': 'inferred_scene_placement',
            'observedFloorHeight': False,
        },
    }
    return digest, context, {'renderFloorY': None}


def test_accepts_digest_bound_inferred_floor_context(bound_context):
    digest, context, source = bound_context

    trusted, failure = validate_fit_time_floor_context(context, digest, source)

    assert failure is None
    assert trusted['renderFloorY'] == pytest.approx(-0.773730732522423)


def test_rejects_wrong_solver_input_digest(bound_context):
    digest, context, source = bound_context

    trusted, failure = validate_fit_time_floor_context(context, 'b' * 64, source)

    assert trusted is None
    assert failure == 'floor_context_solver_input_digest_mismatch'


@pytest.mark.parametrize('bad_floor', [float('nan'), float('inf'), 'tampered'])
def test_rejects_nonfinite_or_tampered_floor_proof(bound_context, bad_floor):
    digest, context, source = bound_context
    context = copy.deepcopy(context)
    context['renderFloorY'] = bad_floor

    trusted, failure = validate_fit_time_floor_context(context, digest, source)

    assert trusted is None
    assert failure == 'inferred_floor_height_invalid'


def test_rejects_missing_provenance_proof(bound_context):
    digest, context, source = bound_context
    context.pop('renderFloorProvenance')

    trusted, failure = validate_fit_time_floor_context(context, digest, source)

    assert trusted is None
    assert failure == 'floor_context_provenance_missing'


def test_explicit_source_floor_takes_precedence_over_inferred_context(bound_context):
    digest, context, _ = bound_context
    source = {'renderFloorY': 0.42, 'renderFloorSource': 'explicit_source_floor'}

    trusted, failure = validate_fit_time_floor_context(context, digest, source)

    assert failure is None
    assert trusted['renderFloorY'] == pytest.approx(0.42)
    assert trusted['renderFloorSource'] == 'explicit_source_floor'
    assert trusted['renderFloorProvenance']['observedFloorHeight'] is True
