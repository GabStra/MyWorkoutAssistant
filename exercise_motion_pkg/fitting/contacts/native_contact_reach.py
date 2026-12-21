"""Fit the reach domain of production's unprotected native contact projection."""
import numpy as np
from scipy.optimize._numdiff import approx_derivative, group_columns
from scipy.sparse import csr_matrix


def restore_height_contact_reach(sampling, cursors, *, cyclic, deadline,
                                 maximum_correction=.008):
    """Make a bounded root-height proposal against the actual playback domain.

    Only height-only bindings qualify: moving the root is not a substitute
    for fitting observed stationary world anchors or protected joint tracks.
    Local rotations, contact evidence, and the sample clock are unchanged.
    The caller must still check the resulting pose against all final gates.
    """
    from time import monotonic

    from scipy.optimize import least_squares

    from exercise_motion_pkg.fitting.contacts.reach_sampling import sample_contact_reach_margins

    coordinates = np.asarray(sampling['coordinates'], dtype=float)
    tracks = sampling.get('contactFootTracks') or {}
    episodes = [episode for side in ('left', 'right')
                for episode in (tracks.get(side) or {}).get('episodes', ())]
    if (tracks.get('version') != 2 or not episodes or 'supportJointTracks' in sampling
            or any(episode.get('mode') != 'verticalOnly' for episode in episodes)):
        return coordinates, {'applied': False, 'reason': 'not_height_only'}

    def measure(values, interior=0.):
        margins, active = sample_contact_reach_margins(
            {**sampling, 'coordinates': values}, cursors, wrap=cyclic)
        return np.maximum(interior - margins, 0.) * active[..., None]

    initial = measure(coordinates)
    peak = float(initial.max(initial=0.))
    report = {'applied': False, 'maximumExcessBeforeMeters': peak}
    if peak == 0.:
        return coordinates, {**report, 'reason': 'already_reachable'}

    count = len(coordinates)
    intervals = np.floor(np.asarray(cursors)[np.any(initial > 0., axis=(1, 2))]).astype(int)
    neighbors = intervals[:, None] + np.arange(-2, 4)
    frames = np.unique(neighbors % count if cyclic else np.clip(neighbors, 0, count - 1))

    def proposal(delta):
        values = coordinates.copy()
        values[frames, 1] += delta
        return values

    def residual(delta):
        if monotonic() >= deadline:
            raise TimeoutError
        shifts = np.zeros(count)
        shifts[frames] = delta
        if cyclic:
            shifts = np.r_[shifts[-1], shifts, shifts[0]]
        return np.r_[1000. * measure(proposal(delta), 5e-5 * (initial > 0.)).ravel(),
                     delta, 2. * np.diff(shifts, n=2)]

    try:
        solution = least_squares(residual, np.zeros(len(frames)), max_nfev=12,
                                 bounds=(-maximum_correction, maximum_correction))
    except TimeoutError:
        return coordinates, {**report, 'reason': 'deadline'}
    values = proposal(solution.x)
    after = float(measure(values).max(initial=0.))
    report['maximumExcessAfterMeters'] = after
    if after > 1e-8:
        return coordinates, {**report, 'reason': 'bounded_proposal_unreachable'}
    return values, {**report, 'applied': True, 'reason': 'reachable',
                    'maximumRootCorrectionMeters': float(np.abs(solution.x).max())}


class NativeContactReachConstraint:
    """Refresh candidate key tracks before measuring actual playback ankle targets.

    Protected-knee material chains are deliberately not covered by this guard;
    the production sampler still validates those through their existing path.
    """
    def __init__(self, rig, tracks, evidence, cursors, *, cyclic, check_budget=None):
        from exercise_motion_pkg.support_joint_tracks import build_support_joint_tracks, validate_support_joint_tracks

        self.rig, self.tracks, self.evidence = rig, tracks, evidence
        self.cursors = np.asarray(cursors, dtype=float)
        self.cyclic, self.check_budget = cyclic, check_budget
        self.support_tracks = build_support_joint_tracks(evidence, rig.names, len(rig.initial))
        if self.support_tracks is not None:
            self.support_tracks = validate_support_joint_tracks(
                self.support_tracks, rig.names, len(rig.initial))
        count, width = rig.initial.shape
        self.shape = (len(self.cursors) * 4, count * width)
        neighbors = np.floor(self.cursors).astype(int)[:, None] + np.arange(-1, 3)
        neighbors = neighbors % count if cyclic else np.clip(neighbors, 0, count - 1)
        rows, columns = [], []
        for side_index, side in enumerate(('left', 'right')):
            if side not in tracks:
                continue
            # Both FK points and refreshed side axes read the complete foot chain.
            slots = {0, 1, 2}
            joint = rig.names.index(f'{side}_foot')
            while joint >= 0:
                if joint in rig.slots:
                    slots.update(range(rig.slots[joint], rig.slots[joint] + 3))
                joint = rig.parents[joint]
            for sample, stencil in enumerate(neighbors):
                for frame in np.unique(stencil):
                    for slot in slots:
                        for bound in range(2):
                            rows.append(sample * 4 + side_index * 2 + bound)
                            columns.append(frame * width + slot)
        self.pattern = csr_matrix((np.ones(len(rows)), (rows, columns)), shape=self.shape)
        self.groups = group_columns(self.pattern)
        self._values = None

    def residual(self, values):
        from exercise_motion_pkg.fitting.contacts.native_track_refresh import _refresh_native_foot_contact_tracks
        from exercise_motion_pkg.fit_identity import _sampling_payload
        from exercise_motion_pkg.fitting.contacts.reach_sampling import sample_contact_reach_margins

        values = np.asarray(values, dtype=float).reshape(self.rig.initial.shape)
        if self._values is not None and np.array_equal(values, self._values):
            return self._rows.copy()
        if self.check_budget is not None:
            self.check_budget()
        sampling = _sampling_payload(self.rig, values)
        sampling['contactFootTracks'] = _refresh_native_foot_contact_tracks(
            self.rig, values, self.tracks, self.evidence)
        if self.support_tracks is not None:
            sampling['supportJointTracks'] = self.support_tracks
            sampling['_supportJointTracksForSampling'] = self.support_tracks
        margins, self.covered_samples = sample_contact_reach_margins(
            sampling, self.cursors, wrap=self.cyclic)
        rows = np.maximum(-margins, 0.)
        self._values, self._rows = values.copy(), rows.ravel()
        return self._rows.copy()

    def unprotected_feasible(self, values):
        """Whether the covered branch lies inside the true two-bone reach domain."""
        return not np.any(self.residual(values) > 0.)

    def jacobian(self, values):
        # Re-evaluate the refreshed key frame on every probe; a fractional-axis
        # derivative alone misses the neighboring keys used by Hermite playback.
        return csr_matrix(approx_derivative(
            self.residual, np.asarray(values, dtype=float).ravel(), method='3-point',
            abs_step=1e-6, sparsity=(self.pattern, self.groups)))
