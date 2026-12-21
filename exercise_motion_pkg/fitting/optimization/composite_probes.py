"""Structural point ownership and sparse finite differences for composite fit residuals."""
from __future__ import annotations

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix


def _greedy_joint_colors(supports):
    """Greedy coloring of the joint conflict graph.

    Supports are structural/probe response masks - a conservative superset of
    true dependencies - so joints sharing a color never co-occur in any row
    and their component probes are exact.
    """
    order = sorted(range(len(supports)),
                   key=lambda j: int(np.count_nonzero(supports[j])), reverse=True)
    colors = []
    for j in order:
        for group in colors:
            if all(not (supports[j] & supports[other]).any() for other in group):
                group.append(j)
                break
        else:
            colors.append([j])
    return colors


def _sparse_from(entries, rows, columns, shape):
    if not entries:
        return csr_matrix(shape)
    return coo_matrix((np.concatenate(entries),
                       (np.concatenate(rows), np.concatenate(columns))),
                      shape=shape).tocsr()


def _point_owner_matrix(rows, width, label, *, joints, report):
    """Per-composite-column point reads plus the unknown distinction.

    Returns ``(matrix, unknown)``. ``matrix[i]`` is the verified set of
    joints column ``i`` may read. ``unknown[i]`` marks a column whose
    owner could not be verified. Unknown columns stay distinct from
    known-empty ones: their structural dependency is resolved from the
    solver pattern, which is a sound superset even for rows that cancel
    under the directional discovery probe. A blanket all-joint
    declaration would instead force every joint into its own color and
    reproduce the degenerate layout this ownership exists to remove.
    """
    if rows is None or len(rows) != width:
        report.setdefault('hybridJacobianPointOwnership', {})[
            label + 'OwnerWidthMismatch'] = {
                'rows': None if rows is None else len(rows),
                'width': int(width)}
        return None, None
    matrix = np.zeros((width, joints), dtype=bool)
    unknown = np.zeros(width, dtype=bool)
    for index, row in enumerate(rows):
        if row is None:
            unknown[index] = True
            continue
        for joint in row:
            matrix[index, joint] = True
    return matrix, unknown


def _geometry_owner_rows(evidence, names, owner):
    """Point-read owners mirroring the geometry_errors column order."""
    from ..contacts.support_measurements import _body_surface_contact_columns, chain_support_plane
    rows = []
    for contact in evidence.get('soleContacts', []):
        rows.append(owner(contact['joints'][1], contact['joints'][2]))
    for group in evidence.get('coplanarGroups', []):
        indices = [names.index(name) for name in group['joints']]
        for other in indices[1:]:
            rows.append(frozenset((indices[0], other)))
        if 'planeOffsetMeters' in group:
            rows.append(frozenset((indices[0],)))
    for chain in evidence.get('nonPenetrationChains', []):
        plane = chain_support_plane(chain, evidence)
        if plane is not None:
            anchor = owner(plane['joints'][0])
            for name in dict.fromkeys(chain['joints'] + chain['endpoints']):
                rows.append(anchor | owner(name))
        else:
            endpoints = owner(*chain['endpoints'])
            for name in chain['joints']:
                rows.append(endpoints | owner(name))
    for joint in evidence.get('_floorMaterialContacts', []):
        side = str(joint).split('_', 1)[0]
        rows.append(owner('pelvis', 'neck', 'left_hip', 'right_hip',
                           side + '_knee', side + '_ankle'))
    for contact in evidence.get('bodySurfaceContacts') or []:
        rows.extend([None] * _body_surface_contact_columns(contact))
    rows.extend([None] * len(evidence.get('_bodySurfaceContactErrors') or []))
    # The actual native residual producer emits declared failures first,
    # then per-side track columns. Mirror that order, not the legacy
    # aggregate geometry pattern order.
    for error in evidence.get('_nativeFootMaterialErrors') or []:
        text = str(error)
        side = ('left' if 'left' in text else
                'right' if 'right' in text else None)
        rows.append(owner(side + '_ankle', side + '_foot')
                    if side else None)
    tracks = evidence.get('_nativeFootMaterialTracks')
    if isinstance(tracks, dict) and tracks.get('version') == 2:
        for side in ('left', 'right'):
            track = tracks.get(side) or {}
            foot = owner(side + '_ankle', side + '_foot')
            for episode in track.get('episodes') or []:
                width = (2 if episode.get('mode') == 'verticalOnly' else 4)
                if episode.get('regionRole') == 'full_sole':
                    width += 6
                rows.extend([foot] * width)
        if evidence.get('_nativeFootMirrorRequired') is True:
            rows.extend([owner('left_hip', 'right_hip',
                                'left_ankle', 'left_foot',
                                'right_ankle', 'right_foot')] * 6)
    fit_constraints = evidence.get('_nativeFullsoleFitConstraints')
    if isinstance(fit_constraints, dict):
        # The native material producer appends three lateral-axis
        # columns per full-sole orientation target. The point composite
        # freezes native side axes and their coordinate derivative is
        # added by the dedicated axis Jacobian, so these columns read no
        # decoded-point coordinates in this probe.
        for _side in (fit_constraints.get('orientationTargets') or {}):
            rows.append(frozenset())
            rows.append(frozenset())
            rows.append(frozenset())
    return rows

def _alignment_owner_rows(evidence, names, owner):
    from ...support_alignment import ANCHORS, support_normal
    if support_normal(evidence, names) is None:
        return []
    hips = owner('left_hip', 'right_hip')
    shoulders = owner('left_shoulder', 'right_shoulder')
    rows = [hips | shoulders]
    for spine in ('spine1', 'spine2', 'spine3'):
        rows.append(hips | shoulders | owner(spine))
    rows.append(hips)
    rows.append(hips | owner('pelvis'))
    return rows


def _interleaved_jacobian_rows(blocks, n_samples):
    # Reorder section-stacked rows into the residual's per-sample
    # interleaved layout. Blocks are (width, offset inside a composite
    # section, source base, composite per-sample width).
    total = sum(width for width, _, _, _ in blocks)
    order = np.empty((n_samples, total), dtype=int)
    off = 0
    for width, inside, base, source_width in blocks:
        sample = np.arange(n_samples, dtype=int)[:, None]
        if inside is None:
            order[:, off:off + width] = base + sample * width + np.arange(width)[None, :]
        else:
            order[:, off:off + width] = base + sample * source_width + inside + np.arange(width)[None, :]
        off += width
    return order.ravel()


def _pattern_joint_support(pattern, row_indices, *, joints, count, width,
                           slots, parents, budget_check):
    """Sound per-joint row masks from the solver dependency pattern.

    A row can read joint j's points only if the pattern ties it to a rotation
    slot of j or an ancestor (every point-reading row also reads that point's
    rotation inputs, so this is a complete superset). Directional probes cannot
    be used here: difference rows can cancel along a probe direction and would
    silently drop true dependencies.
    """
    csc = pattern.tocsc()
    row_indices = np.asarray(row_indices)
    masks = np.zeros((len(row_indices), joints), dtype=bool)
    for j in range(joints):
        budget_check()
        slot_set = set()
        ancestor = j
        while ancestor >= 0:
            if ancestor in slots:
                slot_set.add(slots[ancestor])
            ancestor = parents[ancestor]
        cols = (np.arange(count)[:, None] * width
                + np.fromiter(sorted(slot_set), dtype=int)[None, :]).ravel()
        rows_nz = np.unique(csc[:, cols].indices)
        full = np.zeros(pattern.shape[0], dtype=bool)
        full[rows_nz] = True
        masks[:, j] = full[row_indices]
    return masks


def _composite_probe_jacobian(evaluate, base_rows, bases, ownership, shifts,
                              col_offsets, row0, stride, *, joints, fd_step,
                              joint_support, budget_check, section_timing, clock,
                              joint_colors=None, label='composite',
                              previous_sample_rows=None, column_owner=None,
                              column_unknown=None, batch_evaluate=None):
    """FD Jacobian of a per-sample section composite w.r.t. decoded points.

    ``bases`` are the point arrays the sections read (constrained and
    unconstrained decodes); ``ownership`` maps each column range to the array
    it reads. Rows read one sample (``shifts=1``) or a stencil of ``shifts``
    consecutive samples. ``col_offsets`` maps each composite column to its
    offset inside the residual's per-sample row layout, so structural support
    comes from the solver pattern rows ``row0 + sample * stride + offset``.

    ``column_owner`` is the verified per-column point-read matrix and
    ``column_unknown`` marks columns whose owner could not be verified. Those
    columns are not left to the directional discovery probe alone: the probe
    nudges a joint's components together and cancels for rows that combine
    several of them. Their structural dependency is taken from the solver
    pattern instead, which is a complete superset; a directional hit may still
    widen a support but is never treated as proof of the full dependency.
    """
    if joint_colors is None:
        joint_colors = _greedy_joint_colors

    def probe_evaluate(*args):
        moment = clock()
        try:
            return evaluate(*args)
        finally:
            section_timing(label + '.evaluate', clock() - moment)

    n_frames = len(bases[0])
    width_total = base_rows.shape[1]
    if column_owner is None:
        flat = np.arange(n_frames * width_total)
        residual_rows = (row0 + (flat // width_total) * stride
                         + np.asarray(col_offsets)[flat % width_total])
        structural = joint_support(residual_rows).T
    else:
        if column_owner.shape != (width_total, joints):
            raise ValueError('composite column ownership shape mismatch')
        # Frame-local declared reads, expanded one temporal neighbor on each
        # side so first-difference phase rows and cyclic seams keep their
        # dependencies. The expansion is a sound superset.
        declared = np.tile(column_owner, (n_frames, 1))
        shaped = declared.reshape(n_frames, width_total, joints)
        if n_frames > 1:
            shaped = (shaped | np.roll(shaped, 1, axis=0)
                      | np.roll(shaped, -1, axis=0))
        structural = shaped.reshape(-1, joints).T
        if column_unknown is not None:
            unknown = np.asarray(column_unknown, dtype=bool)
            if unknown.shape != (width_total,):
                raise ValueError('composite unknown column mask shape mismatch')
            unknown_columns = np.flatnonzero(unknown)
            if unknown_columns.size:
                # Unverified columns still own a complete structural
                # dependency: the solver pattern ties every point-reading row
                # to the rotation slots of the joints it can read, including
                # rows that combine components and cancel under the discovery
                # probe. Leaving these all-false silently drops real entries.
                frames = np.repeat(np.arange(n_frames), unknown_columns.size)
                columns = np.tile(unknown_columns, n_frames)
                row_indices = (row0 + frames * stride
                               + np.asarray(col_offsets)[columns])
                masks = joint_support(row_indices)
                slots = frames * width_total + columns
                for joint in range(joints):
                    structural[joint, slots] |= masks[:, joint]
    # When every column's point ownership is verified and none is uncertain,
    # ``structural`` is already a sound, complete superset of the points each
    # row can read. The directional discovery probe can only *widen* support,
    # never prove absence, so it cannot add a real dependency in that case and
    # is skipped. Skipping removes one full composite evaluation per joint while
    # preserving the exact Jacobian entries (any support superset that still
    # covers the true rows yields identical finite differences). Unknown-owner
    # columns stay on the discovery path: there ``structural`` is not proven
    # complete, so the conservative widening probe is retained.
    complete_structural = (column_owner is not None
                           and column_unknown is not None
                           and not bool(np.any(column_unknown)))
    supports = []
    for j in range(joints):
        budget_check()
        if complete_structural:
            supports.append(structural[j])
            continue
        # The discovery probe nudges a joint's X/Y/Z together, so it can miss
        # rows that combine components. It only widens the sound structural
        # support above; a zero response is never treated as proof of absence.
        probes = [base.copy() for base in bases]
        for base in probes:
            base[:, j, :] += fd_step
        directional = (probe_evaluate(*probes) - base_rows).ravel() != 0.
        supports.append(structural[j] | directional)
    colors = joint_colors(supports)
    uncertain_columns = (np.ones(width_total, dtype=bool)
                         if column_owner is None or column_unknown is None
                         else np.asarray(column_unknown, dtype=bool))
    metadata = {
        'owned': column_owner is not None,
        'jointColorCount': len(colors),
        'uncertainColumnCount': int(np.count_nonzero(uncertain_columns)),
    }
    rows, columns_out, entries = [], [], []

    def probe_sets():
        for _, _, array_index in ownership:
            for group in colors:
                for comp in range(3):
                    for c in range(shifts):
                        frames = np.arange(c, n_frames, shifts)
                        # Keep unchanged bases by identity so their residual
                        # sections can reuse this Jacobian's baseline rows.
                        probes = list(bases)
                        probes[array_index] = bases[array_index].copy()
                        for j in group:
                            if shifts == 1:
                                probes[array_index][:, j, comp] += fd_step
                            else:
                                probes[array_index][frames, j, comp] += fd_step
                        yield probes

    # The probes are independent of one another: a pool (when it proves equal
    # on the batch) evaluates them together, otherwise they run lazily here in
    # the original order with the budget check between probes.
    pooled = None
    if batch_evaluate is not None:
        budget_check()
        pooled = batch_evaluate([tuple(probes) for probes in probe_sets()])
    support_indices = [np.flatnonzero(s) for s in supports]
    prev_flat = (None if previous_sample_rows is None
                 else np.asarray(previous_sample_rows, dtype=np.int64).ravel())
    results = iter(pooled if pooled is not None
                   else (probe_evaluate(*probes) for probes in probe_sets()))
    for start, end, array_index in ownership:
        for group in colors:
            for comp in range(3):
                for c in range(shifts):
                    budget_check()
                    diff = ((next(results) - base_rows) / fd_step).ravel()
                    for j in group:
                        s_idx = support_indices[j]
                        if not s_idx.size:
                            continue
                        if s_idx.size == diff.size:
                            hit = np.flatnonzero(diff)
                        else:
                            hit = s_idx[diff[s_idx] != 0.]
                        if not hit.size:
                            continue
                        output_frames = hit // width_total
                        out_match = (output_frames % shifts) == c
                        if prev_flat is None:
                            if not np.any(out_match):
                                continue
                            sel_hits = hit[out_match]
                            sel_frames = output_frames[out_match]
                            rows.append(sel_hits)
                            columns_out.append((sel_frames * joints + j) * 3 + comp)
                            entries.append(diff[sel_hits])
                            continue
                        prev_vals = prev_flat[hit]
                        prev_match = (prev_vals >= 0) & ((prev_vals % shifts) == c)
                        only_one = out_match ^ prev_match
                        if np.any(only_one):
                            oh = hit[only_one]
                            of = np.where(
                                out_match[only_one], output_frames[only_one], prev_vals[only_one]
                            )
                            rows.append(oh)
                            columns_out.append((of * joints + j) * 3 + comp)
                            entries.append(diff[oh])
                        collisions = np.flatnonzero(out_match & prev_match)
                        if collisions.size:
                            col_hits, col_frames, col_entries = [], [], []
                            for idx in collisions:
                                hit_index = int(hit[idx])
                                output_frame = int(output_frames[idx])
                                previous = int(prev_vals[idx])
                                # A cyclic seam on an odd frame count can put
                                # both neighbors in one color. Probe only these
                                # colliding rows/frame pairs separately instead
                                # of assigning their summed derivative to one.
                                for frame in (output_frame, previous):
                                    exact_probes = list(bases)
                                    exact_probes[array_index] = bases[array_index].copy()
                                    exact_probes[array_index][frame, j, comp] += fd_step
                                    exact_diff = (
                                        evaluate(*exact_probes).ravel()[hit_index]
                                        - base_rows.reshape(-1)[hit_index]
                                    ) / fd_step
                                    if exact_diff:
                                        col_hits.append(hit_index)
                                        col_frames.append(frame)
                                        col_entries.append(exact_diff)
                            if col_hits:
                                rows.append(np.asarray(col_hits, dtype=int))
                                columns_out.append(
                                    (np.asarray(col_frames, dtype=int) * joints + j) * 3 + comp
                                )
                                entries.append(np.asarray(col_entries, dtype=float))
    return _sparse_from(entries, rows, columns_out,
                        (n_frames * width_total, n_frames * joints * 3)), metadata
