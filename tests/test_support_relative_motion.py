import numpy as np
import pytest
from exercise_motion_pkg.support_relative_motion import (
    preserve_support_relative_axis,
    support_relative_excursion_metrics,
)


def test_restores_supported_motion_without_erasing_asymmetry():
    # root, left hip/knee/ankle, right hip/knee/ankle, free hand
    one = np.array([[0, .8, 0],[-.2,.8,0],[-.2,.4,.3],[-.2,0,0],[.2,.8,0],[.2,.4,.3],[.2,0,0],[.5,1.0,.2]],float)
    stable = np.stack([one,one.copy(),one.copy()]); source=stable.copy(); source[1:,:,[1]] += np.array([.03,.06])[:,None,None]
    # Moving reference feet encode the motion lost during support stabilization.
    source[:,[3,6],1] -= np.array([0,.03,.06])[:,None]
    out,report=preserve_support_relative_axis(source,stable,root_index=0,support_indices=(3,6),chains=((1,2,3),(4,5,6)),axis=(0,1,0),max_shift=.13)
    assert np.allclose(out[:,[3,6]],stable[:,[3,6]])
    assert report['afterRange'] == pytest.approx(report['referenceRange'])
    assert np.allclose(np.linalg.norm(out[:,2]-out[:,1],axis=1),np.linalg.norm(stable[:,2]-stable[:,1],axis=1))
    assert np.allclose(out[:,7]-out[:,0],stable[:,7]-stable[:,0])
    assert not np.allclose(out[:,7,0],-out[:,7,0])


def test_refuses_unbounded_or_unreachable_correction():
    pose=np.array([[[0,.8,0],[0,.8,0],[0,.4,.3],[0,0,0]]]*2,float)
    ref=pose.copy(); ref[1,:,1]+=.2; ref[1,3,1]-=.2
    with pytest.raises(ValueError,match='bound'):
        preserve_support_relative_axis(ref,pose,root_index=0,support_indices=(3,),chains=((1,2,3),),axis=(0,1,0),max_shift=.01)
    with pytest.raises(ValueError,match='unreachable'):
        preserve_support_relative_axis(ref,pose,root_index=0,support_indices=(3,),chains=((1,2,3),),axis=(0,1,0),max_shift=1)


def test_tapers_only_explicit_support_episode_and_refuses_uncertain_source():
    pose = np.array([[[0, .8, 0], [-.2, .8, 0], [-.2, .4, .3], [-.2, 0, 0]]]*6, float)
    ref = pose.copy()
    ref[:, 0, 1] = [.8, .81, .82, .83, .84, .85]
    ref[:, 3, 1] = [0, 0, 0, 0, 0, 0]
    active = np.array([False, True, True, True, True, False])
    out, _ = preserve_support_relative_axis(
        ref, pose, root_index=0, support_indices=(3,), chains=((1, 2, 3),),
        axis=(0, 1, 0), max_shift=.5, supported_mask=active, boundary_frames=1)
    assert np.allclose(out[[0, 5]], pose[[0, 5]])
    assert np.allclose(out[[1, 4]], pose[[1, 4]])
    assert np.allclose(out[1, 3], pose[1, 3])
    assert np.allclose(out[4, 3], pose[4, 3])
    assert not np.allclose(out[2, 0], pose[2, 0])
    assert np.allclose(np.linalg.norm(out[:, 2]-out[:, 1], axis=1),
                       np.linalg.norm(pose[:, 2]-pose[:, 1], axis=1))
    with pytest.raises(ValueError, match='confidence'):
        preserve_support_relative_axis(
            ref, pose, root_index=0, support_indices=(3,), chains=((1, 2, 3),),
            axis=(0, 1, 0), max_shift=.5, supported_mask=active,
            source_confidence=np.array([1, 1, .2, 1, 1, 1]))


def test_each_plant_uses_its_own_baseline_and_leaves_other_frames_untouched():
    pose = np.array([[[0, .8, 0], [0, .8, 0], [0, .4, .3], [0, 0, 0]]]*7, float)
    # Unsupported first frame is fully extended and cannot define a bend plane.
    pose[0, 2] = [0, .4, 0]
    ref = pose.copy()
    # The reference changes during the gap, then stays constant during the
    # second plant. No correction should be imported into that episode.
    ref[:, 0, 1] += [0, 0, .02, .10, .10, .10, .10]
    active = np.array([False, True, True, False, True, True, False])
    out, _ = preserve_support_relative_axis(
        ref, pose, root_index=0, support_indices=(3,), chains=((1, 2, 3),),
        axis=(0, 1, 0), max_shift=.2, supported_mask=active)
    assert out[2, 0, 1] == pytest.approx(pose[2, 0, 1] + .02)
    assert np.array_equal(out[[0, 1, 3, 4, 5, 6]], pose[[0, 1, 3, 4, 5, 6]])


def test_excursion_metrics_compare_each_sample_and_keep_episodes_separate():
    pose = np.zeros((8, 2, 3))
    ref = pose.copy()
    ref[:, 0, 1] = [0, 1, 2, 3, 4, 5, 6, 7]
    active = np.array([False, True, True, False, True, True, True, False])
    candidate = ref.copy()
    candidate[1:3, 0, 1] += .2
    candidate[4:7, 0, 1] += [.1, -.2, .3]
    metrics = support_relative_excursion_metrics(
        ref, candidate, root_index=0, support_indices=(1,), axis=(0, 1, 0),
        supported_mask=active)
    assert [(e['startFrame'], e['endFrameExclusive']) for e in metrics['episodes']] == [
        (1, 3), (4, 7)]
    assert metrics['episodes'][0]['rangeError'] == pytest.approx(0)
    assert metrics['episodes'][0]['maxSameFrameError'] == pytest.approx(.2)
    assert metrics['episodes'][1]['rangeError'] == pytest.approx(.2)
    assert metrics['maxSameFrameError'] == pytest.approx(.3)
