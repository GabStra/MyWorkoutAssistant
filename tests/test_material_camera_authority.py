import hashlib

from exercise_motion_pkg import foot_contact_observation
from exercise_motion_pkg import source_support_tracking
from exercise_motion_pkg.body_support_observation import _stance_has_conflicting_observations
from exercise_motion_pkg.contact_constraints import is_stationary_contact
from exercise_motion_pkg.source_support_tracking import material_episode_scene_registered


def _material(reference='registered_scene', *, passed=True, digest='source-sha'):
    return {
        'side': 'right',
        'sourceVideoSha256': digest,
        'status': 'verified' if passed else 'failed',
        'passed': passed,
        'heel': {'reference': reference},
        'toe': {'reference': reference},
    }


def test_region_material_registration_requires_only_its_own_patch():
    registered_forefoot = {
        'regionRole': 'forefoot', 'toe': {'reference': 'registered_scene'},
    }
    assert material_episode_scene_registered(registered_forefoot)
    assert not material_episode_scene_registered(
        {'regionRole': 'forefoot', 'toe': {'reference': 'source_image'}})
    assert not material_episode_scene_registered({'regionRole': 'forefoot'})


def test_material_scene_registration_controls_material_contact_authority():
    registered_positive = _material()
    registered_negative = _material(passed=False)
    raw_positive = _material('source_image')
    missing_registration = {'passed': True}

    assert material_episode_scene_registered(registered_positive)
    assert not material_episode_scene_registered(registered_negative | {'toe': {'reference': 'source_image'}})
    assert not material_episode_scene_registered(raw_positive)
    assert not material_episode_scene_registered(missing_registration)

    assert is_stationary_contact({
        'contactMotion': 'stationary', 'materialStationarityEvidence': registered_positive,
    })
    assert not is_stationary_contact({
        'contactMotion': 'stationary', 'materialStationarityEvidence': registered_negative,
    })
    assert not is_stationary_contact({
        'contactMotion': 'stationary', 'materialStationarityEvidence': raw_positive,
    })
    # Other independently observed contact types do not depend on shoe registration.
    assert is_stationary_contact({'contactMotion': 'stationary', 'source': 'visual_hand_contact'})


def test_only_registered_same_source_material_negative_is_a_stance_conflict():
    digest = 'same-source-sha'

    def evidence(material):
        return {
            'sourceVideoSha256': digest,
            'footPatchEvidence': {
                'sourceVideoSha256': digest,
                'feet': {'right': {'states': ['full_sole'] * 4}},
                'materialStationarityEvidence': {
                    'sourceVideoSha256': digest,
                    'episodes': [material],
                },
            },
        }

    assert not _stance_has_conflicting_observations(
        evidence(_material('source_image', passed=False, digest=digest)), 'right',
    )
    assert _stance_has_conflicting_observations(
        evidence(_material(passed=False, digest=digest)), 'right',
    )
    assert not _stance_has_conflicting_observations(
        evidence(_material(passed=False, digest='foreign-source-sha')), 'right',
    )


def test_unregistered_cached_positive_cannot_promote_a_foot_contact(tmp_path, monkeypatch):
    video = tmp_path / 'source.mp4'
    video.write_bytes(b'source bytes')
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    states = ['full_sole'] * 4
    contact = {
        'jointName': 'right_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'unknown',
        'startFrame': 0, 'endFrame': 3,
    }
    patch = {
        'available': True, 'sourceVideoSha256': digest,
        'sourceFrameCount': 4, 'sourceFps': 25.,
        'sourceTimeBasis': 'absolute_source_video', 'sourceTimeOriginSec': 0.,
        'sourceTimesSec': [index / 25. for index in range(4)],
        'feet': {'right': {'states': states}}, 'contacts': [contact],
    }
    observations = {
        'available': True, 'sourceVideoSha256': digest,
        'imageWidth': 640, 'imageHeight': 360,
        'frames': [
            {'joints': {
                'right_heel': {'image': [.5, .8], 'confidence': .95},
                'right_toe': {'image': [.58, .8], 'confidence': .95},
            }} for _ in states
        ],
    }

    def classify(*_args, **_kwargs):
        return patch

    def track(_video_path, _observations, _patch, episodes, *, cache_dir):
        return {
            'available': True,
            'sourceVideoSha256': digest,
            'episodes': [{
                **episodes[0], **_material('source_image', digest=digest),
                'episodeId': episodes[0]['episodeId'],
            }],
        }

    monkeypatch.setattr(foot_contact_observation, 'classify_foot_contacts', classify)
    monkeypatch.setattr(source_support_tracking, 'observe_foot_material_episodes', track)

    result = foot_contact_observation.add_observed_foot_contacts(
        {'contacts': []}, observations, {'frames': []}, source_video_path=video,
    )

    promoted = result['footPatchEvidence']['contacts'][0]
    assert promoted['contactMotion'] == 'unknown'
    assert 'materialStationarityEvidence' not in promoted
    assert 'anchorGroupId' not in promoted
def _stationary_material_fixture(tmp_path, monkeypatch, *, status, reference):
    video = tmp_path / 'source.mp4'
    video.write_bytes(b'stationary source bytes')
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    states = ['full_sole'] * 4
    contact = {
        'jointName': 'right_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'stationary',
        'startFrame': 0, 'endFrame': 3, 'anchorGroupId': 'right:toe:0',
    }
    patch = {
        'available': True, 'sourceVideoSha256': digest,
        'sourceFrameCount': 4, 'sourceFps': 25.,
        'sourceTimeBasis': 'absolute_source_video', 'sourceTimeOriginSec': 0.,
        'sourceTimesSec': [index / 25. for index in range(4)],
        'feet': {'right': {'states': states}}, 'contacts': [contact],
    }
    observations = {
        'available': True, 'sourceVideoSha256': digest,
        'imageWidth': 640, 'imageHeight': 360,
        'frames': [
            {'joints': {
                'right_heel': {'image': [.5, .8], 'confidence': .95},
                'right_toe': {'image': [.58, .8], 'confidence': .95},
            }} for _ in states
        ],
    }

    def classify(*_args, **_kwargs):
        return patch

    def track(_video_path, _observations, _patch, episodes, *, cache_dir):
        passed = status == 'verified'
        return {
            'available': True,
            'sourceVideoSha256': digest,
            'episodes': [{
                **episodes[0],
                'episodeId': episodes[0]['episodeId'],
                'sourceVideoSha256': digest,
                'status': status,
                'passed': passed,
                'heel': {'reference': reference},
                'toe': {'reference': reference},
            }],
        }

    monkeypatch.setattr(foot_contact_observation, 'classify_foot_contacts', classify)
    monkeypatch.setattr(source_support_tracking, 'observe_foot_material_episodes', track)
    result = foot_contact_observation.add_observed_foot_contacts(
        {'contacts': []}, observations, {'frames': []}, source_video_path=video,
    )
    return result['footPatchEvidence']['contacts'][0]


def test_observed_ground_stationary_window_gets_material_provenance_only(tmp_path, monkeypatch):
    promoted = _stationary_material_fixture(
        tmp_path, monkeypatch, status='verified', reference='registered_scene')

    # The window is already stationary from the observed ground line; the
    # material measurement is recorded as provenance and does not replace its
    # independently observed correspondence identity.
    assert promoted['contactMotion'] == 'stationary'
    assert promoted['anchorGroupId'] == 'right:toe:0'
    assert promoted.get('ankleAnchorGroupId') is None
    assert promoted['materialStationarityEvidence']['passed'] is True
    assert promoted['materialAnchorIdentity']['materialProvenanceOnly'] is True
    assert promoted['materialAnchorIdentity']['footAnchorGroupId'] == 'right:toe:0'
    assert promoted['materialAnchorIdentity']['observedMaterialFootGroupId'].startswith(
        'source-material:')
    assert is_stationary_contact(promoted)


def test_registered_material_rejection_fails_closed_on_stationary_window(tmp_path, monkeypatch):
    rejected = _stationary_material_fixture(
        tmp_path, monkeypatch, status='failed', reference='registered_scene')

    # A registered rejection is retained on the contact so the shared
    # stationarity gate refuses it instead of trusting the 2D ground line.
    assert rejected['contactMotion'] == 'stationary'
    assert rejected['anchorGroupId'] == 'right:toe:0'
    assert rejected['materialStationarityEvidence']['passed'] is False
    assert rejected['materialAnchorIdentity']['materialProvenanceOnly'] is True
    assert rejected['materialAnchorIdentity']['materialPassed'] is False
    assert not is_stationary_contact(rejected)


def test_unregistered_material_cannot_promote_or_revoke_a_stationary_window(tmp_path, monkeypatch):
    unregistered = _stationary_material_fixture(
        tmp_path, monkeypatch, status='verified', reference='source_image')

    assert unregistered['contactMotion'] == 'stationary'
    assert unregistered['anchorGroupId'] == 'right:toe:0'
    assert 'materialStationarityEvidence' not in unregistered
    assert is_stationary_contact(unregistered)

def _two_window_material_result(tmp_path, monkeypatch, contacts, count, *, digest='seam-sha'):
    video = tmp_path / 'seam.mp4'
    video.write_bytes(b'seam source bytes')
    actual = hashlib.sha256(video.read_bytes()).hexdigest()
    states = ['full_sole'] * count
    patch = {
        'available': True, 'sourceVideoSha256': actual,
        'sourceFrameCount': count, 'sourceFps': 25.,
        'sourceTimeBasis': 'absolute_source_video', 'sourceTimeOriginSec': 0.,
        'sourceTimesSec': [index / 25. for index in range(count)],
        'feet': {'right': {'states': states}},
        'contacts': contacts,
    }
    observations = {
        'available': True, 'sourceVideoSha256': actual,
        'imageWidth': 640, 'imageHeight': 360,
        'frames': [
            {'joints': {
                'right_heel': {'image': [.5, .8], 'confidence': .95},
                'right_toe': {'image': [.58, .8], 'confidence': .95},
            }} for _ in states
        ],
    }

    def classify(*_args, **_kwargs):
        return patch

    def track(_video_path, _observations, _patch, episodes, *, cache_dir):
        return {
            'available': True,
            'sourceVideoSha256': actual,
            'episodes': [{
                **episode,
                'sourceVideoSha256': actual,
                'status': 'verified',
                'passed': True,
                'heel': {'reference': 'registered_scene'},
                'toe': {'reference': 'registered_scene'},
            } for episode in episodes],
        }

    monkeypatch.setattr(foot_contact_observation, 'classify_foot_contacts', classify)
    monkeypatch.setattr(source_support_tracking, 'observe_foot_material_episodes', track)
    result = foot_contact_observation.add_observed_foot_contacts(
        {'contacts': []}, observations, {'frames': []}, source_video_path=video,
    )
    return actual, result['footPatchEvidence']['contacts']


def test_promoted_loop_seam_half_adopts_the_other_half_anchor(tmp_path, monkeypatch):
    count = 10
    start_half = {
        'jointName': 'right_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'stationary',
        'startFrame': 0, 'endFrame': 2, 'anchorGroupId': 'right:toe:0',
    }
    end_half = {
        'jointName': 'right_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'unknown',
        'startFrame': 7, 'endFrame': 9,
    }
    digest, contacts = _two_window_material_result(
        tmp_path, monkeypatch, [start_half, end_half], count)

    promoted = contacts[1]
    # The promoted end half is the same plant as the stationary start half on the
    # other side of the loop seam, so it adopts that correspondence identity
    # instead of minting an unrelated source-material anchor. Its own material
    # measurement is still recorded for provenance.
    assert promoted['contactMotion'] == 'stationary'
    assert promoted['anchorGroupId'] == 'right:toe:0'
    assert promoted['materialAnchorIdentity']['loopSeamPartner'] is True
    assert promoted['materialAnchorIdentity']['footAnchorGroupId'] == 'right:toe:0'
    assert promoted['materialAnchorIdentity']['observedMaterialFootGroupId'].startswith(
        'source-material:')
    assert promoted['materialStationarityEvidence']['sourceVideoSha256'] == digest
    assert is_stationary_contact(promoted)


def test_promoted_non_seam_window_keeps_a_distinct_anchor(tmp_path, monkeypatch):
    count = 10
    start_half = {
        'jointName': 'right_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'stationary',
        'startFrame': 0, 'endFrame': 2, 'anchorGroupId': 'right:toe:0',
    }
    interior = {
        'jointName': 'right_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'unknown',
        'startFrame': 4, 'endFrame': 6,
    }
    _digest, contacts = _two_window_material_result(
        tmp_path, monkeypatch, [start_half, interior], count)

    promoted = contacts[1]
    assert promoted['contactMotion'] == 'stationary'
    assert promoted['anchorGroupId'].startswith('source-material:')
    assert promoted['anchorGroupId'] != 'right:toe:0'
    assert promoted['materialAnchorIdentity']['loopSeamPartner'] is False
