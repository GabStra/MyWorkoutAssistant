import json
import numpy as np
from exercise_motion_pkg import sequence_geometry, motion_io, reconstruction_compat
from exercise_motion_pkg.infrastructure import motion_io as reader
from exercise_motion_pkg.fitting.anatomy import frame_basis as axes
from exercise_motion_pkg.fitting.contacts.observed_pins import observed_contact_pins


def test_retained_path_prefers_current(tmp_path):
    assert motion_io.load_motion_json is reader.load_motion_json
    assert reconstruction_compat.retained_reconstruction_path is reader.retained_reconstruction_path
    current = tmp_path / 'reconstruction' / 'reconstruction.json'
    legacy = tmp_path / 'wham' / 'wham.json'
    legacy.parent.mkdir()
    data = dict(fps=25,jointNames=['foot'],positions=[[[1,2,3]]])
    legacy.write_text(json.dumps(data))
    assert motion_io.load_motion_json(current).frames[0].joints['foot'] == (1,2,3)
    current.parent.mkdir()
    current.write_text(json.dumps({**data, 'fps': 30}))
    assert reader.load_motion_json(current).fps == 30


def test_frame_basis_and_observed_pin_extraction():
    assert axes.frame_basis is sequence_geometry.frame_basis
    up = np.array([[0.,1.,0.],[1.,0.,0.]])
    basis = axes.frame_basis(up, up)
    np.testing.assert_allclose(basis.transpose(0,2,1) @ basis, np.tile(np.eye(3),(2,1,1)))
    names = ['left_foot','left_ankle']
    support = {'contacts':[dict(jointName='left_foot',contactState='full_sole',
                               contactMotion='stationary',startFrame=1,endFrame=2)]}
    pins = observed_contact_pins(names, 4, support)
    np.testing.assert_array_equal(pins, [[0,0],[1,1],[1,1],[0,0]])
    np.testing.assert_array_equal(pins, sequence_geometry.contact_mask({}, names, 4, support_evidence=support))
