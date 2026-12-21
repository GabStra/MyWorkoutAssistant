"""Opt-in CUDA evaluation of selected hard-margin probe rows.

``EXERCISE_MOTION_PROBE_BACKEND`` selects ``cpu`` (default), ``cuda_shadow``
(evaluate on CUDA, compare, always return CPU rows) or ``cuda`` (hybrid: workers sample, the GPU
computes the hinge/native-floor rows). ``cuda_sampler_shadow`` / ``cuda_sampler`` additionally run the
contact-aware playback sampler itself on the device (``coupled_gpu_sampling``): workers only build compact
probe plans and the CPU-owned rows from the device-produced samples; probes outside the supported class
or with any invalid reach fall back, as complete probes, to the hybrid path.

Scope, measured rather than assumed: the contact-aware playback sampler (material
frames, contact IK, rolling-sole episodes) is branch- and Python-loop-heavy and is
not ported. The pool workers keep running it, once per probe, and hand back the
sampled poses of the requested samples; the row families listed in ``FAMILIES``
are then computed here in float64, batched across every probe and sample of the
window, and scattered over the CPU rows in their original order and multiplicity.
Everything else (perturbations, coloring, subtraction, sparse assembly, LP,
trust regions, admission) stays on the CPU, and any unsupported input, device
failure, nonfinite output or parity failure falls back to the CPU rows.
"""
from __future__ import annotations

import os
import time

import numpy as np

BACKEND_ENV_VAR = "EXERCISE_MOTION_PROBE_BACKEND"
MODES = ("cpu", "cuda_shadow", "cuda", "cuda_sampler_shadow", "cuda_sampler")
HINGE_PREFIX = "repair_hinge_direction:"
FLOOR_SUFFIX = "_native_floor"
FAMILIES = (HINGE_PREFIX, "left" + FLOOR_SUFFIX, "right" + FLOOR_SUFFIX)
SKIP_PREFIXES = FAMILIES
PARITY_RTOL, PARITY_ATOL = 1e-9, 1e-11
MIN_FREE_MIB = 1024
SIN_RELIABLE = float(np.sin(np.deg2rad(15.)))


def probe_backend_mode():
    mode = os.environ.get(BACKEND_ENV_VAR, "cpu").strip().casefold() or "cpu"
    if mode not in MODES:
        raise ValueError(f"{BACKEND_ENV_VAR} must be one of {MODES}, not {mode!r}")
    return mode


class GpuProbeBackend:
    """Solve-local accelerator; one CUDA context, created on first use."""

    def __init__(self, problem, evidence, margin_holder, mode):
        self.problem, self.evidence, self.holder, self.mode = problem, evidence, margin_holder, mode
        self.disabled, self.failure = False, None
        self.stats = {"batches": 0, "probes": 0, "rows": 0, "gpuRows": 0, "fallbackBatches": 0,
                      "shadowMismatches": 0, "maxAbsDifference": 0., "signChanges": 0,
                      "seconds": {}, "setupSeconds": 0.}
        self._device = self._torch = None
        self._static = {}
        self._sampler_statics = {}
        self._center_for_static = None
        self._verified_centers = set()

    # ---- lifecycle -------------------------------------------------------------------------
    @property
    def live(self):
        return self.mode in ("cuda", "cuda_sampler")

    @property
    def shadow(self):
        return self.mode in ("cuda_shadow", "cuda_sampler_shadow")

    @property
    def uses_sampler(self):
        return self.mode.startswith("cuda_sampler")

    def disable(self, reason):
        if not self.disabled:
            self.disabled, self.failure = True, reason
            self.evidence.event("gpu_probe_backend_disabled", reason=str(reason))

    def close(self):
        self._static.clear()
        if self._torch is not None:
            self.stats["peakVramMiB"] = self._torch.cuda.max_memory_allocated() / 2**20
            self._torch.cuda.empty_cache()
        self.evidence.event("gpu_probe_backend_stats", **{("timings" if key == "seconds" else key): value for key, value in self.stats.items()})

    def _init_device(self):
        if self._torch is not None:
            return
        started = time.perf_counter()
        import torch

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA is unavailable")
        from exercise_motion_pkg.gpu_lock import resolve_stage_cuda_device

        self._torch = torch
        self._device = torch.device(resolve_stage_cuda_device("cuda"))
        torch.zeros(1, device=self._device)  # context creation belongs to setup, not to a batch
        torch.cuda.reset_peak_memory_stats(self._device)
        self.stats["setupSeconds"] += time.perf_counter() - started

    # ---- immutable per-problem / per-grid data ----------------------------------------------
    def _static_for(self, subdivisions):
        cached = self._static.get(subdivisions)
        if cached is not None:
            return cached
        started = time.perf_counter()
        torch, device, problem = self._torch, self._device, self.problem
        from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS

        names = list(problem.rig.names)
        index = {name: i for i, name in enumerate(names)}
        context = getattr(problem, "admission_context", None)
        if context is None:
            raise _Unsupported("no immutable admission context")
        for needed in ("pelvis", "left_hip", "right_hip", "left_shoulder", "right_shoulder", "neck"):
            if needed not in index:
                raise _Unsupported(f"rig lacks {needed}")
        specs = [spec for spec in ARTICULATIONS
                 if spec[0].endswith(("_knee", "_elbow")) and all(n in index for n in spec[1:4])]
        grid = problem.count * subdivisions
        cursors = (np.arange(problem.count)[:, None] + np.arange(subdivisions) / subdivisions).ravel()
        if not problem.cyclic:
            cursors = np.minimum(cursors, problem.count - 1)
        first = np.floor(cursors).astype(int)
        last = np.ceil(cursors).astype(int)
        last = last % problem.count if problem.cyclic else np.minimum(last, problem.count - 1)
        alpha = cursors - first
        _, _, admission_source, _, _, _ = problem._reference_samples_for_subdivisions(
            subdivisions, first, last, alpha)
        hinge_context = getattr(problem, "_hinge_contexts", {}).get(subdivisions)
        if (admission_source is None or hinge_context is None
                or getattr(hinge_context, "source_frames", None) is None
                or any(body is None for body in hinge_context.source_body)
                or not all(spec[0] in hinge_context.blocks for spec in specs)):
            raise _Unsupported("hinge source context is not sample-local")
        authority = np.asarray(context["directionAuthority"])
        authority_rows = authority[first] & authority[last]
        labels = {label: i for i, label in enumerate(problem.labels)}
        width = len(problem.labels)
        hinge = []
        for label, a, h, b, tolerance in specs:
            column = labels.get(HINGE_PREFIX + label)
            if column is None:
                continue
            block = hinge_context.blocks[label]
            valid = np.array([value is not None for value in block["source"]]) & np.asarray(block["support"])
            source_parent = np.zeros((grid, 3))
            source_bend = np.zeros((grid, 3))
            for sample in np.flatnonzero(valid):
                source_parent[sample], source_bend[sample] = block["source"][sample]
            hinge.append(dict(
                label=label, column=column, knee=label.endswith("_knee"), tolerance=float(tolerance),
                joints=tuple(index[n] for n in (a, h, b)),
                valid=torch.as_tensor(valid, device=device),
                parent=torch.as_tensor(source_parent, device=device),
                bend=torch.as_tensor(source_bend, device=device),
                auth=torch.as_tensor(np.all(authority_rows[:, [index[n] for n in (a, h, b)]], axis=1),
                                     device=device)))
        floor = []
        geometry = problem.geometry
        for side in ("left", "right"):
            column = labels.get(side + FLOOR_SUFFIX)
            side_geometry = geometry["sides"][side]
            profile = side_geometry.get("footProfile")
            if column is not None:
                if profile is None or int(profile.get("version", 0)) < 3:
                    raise _Unsupported("native shoe profile older than v3")
                floor.append(dict(
                    column=column, side=side, ankle=index[side + "_ankle"], foot=index[side + "_foot"],
                    reference_length=float(side_geometry["ankleToFootJointLengthMeters"]),
                    heel=np.asarray(side_geometry["heelFromAnkleLocalMeters"], float),
                    toe=np.asarray(side_geometry["toeFromAnkleLocalMeters"], float),
                    half_width=.5 * float(profile["widthMeters"])))
        ref = torch.as_tensor(np.ascontiguousarray(admission_source), device=device)
        used = sorted({j for spec in hinge for j in spec["joints"]}
                      | {index[n] for n in ("pelvis", "left_hip", "right_hip", "left_shoulder",
                                            "right_shoulder", "neck")}
                      | {j for f in floor for j in (f["ankle"], f["foot"])})
        static = dict(width=width, grid=grid, names=names, index=index, hinge=hinge, floor=floor,
                      ref=ref, used=used, position={j: k for k, j in enumerate(used)},
                      columns={spec["column"]: ("hinge", k) for k, spec in enumerate(hinge)}
                      | {f["column"]: ("floor", k) for k, f in enumerate(floor)})
        self._static[subdivisions] = static
        self.stats["setupSeconds"] += time.perf_counter() - started
        return static

    # ---- batched math ----------------------------------------------------------------------
    def _hinge_margins(self, static, points, frames):
        """points [N, used, 3], frames [N] grid sample ids -> {label: margins [N]}."""
        torch = self._torch
        pos = static["position"]
        ref = static["ref"][frames]

        def point(tensor, name):
            return tensor[:, pos[static["index"][name]]]

        def unit(vector):
            length = torch.sqrt((vector * vector).sum(-1, keepdim=True))
            return vector * (1.0 / length), (length[..., 0] > 1e-8)

        def cross(u, v):
            return torch.linalg.cross(u, v, dim=-1)

        def angles(a, b, c):
            u, v = a - b, c - b
            denominator = torch.linalg.norm(u, dim=-1) * torch.linalg.norm(v, dim=-1)
            return torch.arccos(torch.clamp((u * v).sum(-1) / torch.clamp(denominator, min=1e-12), -1., 1.))

        hips = point(points, "right_hip") - point(points, "left_hip")
        shoulders = point(points, "right_shoulder") - point(points, "left_shoulder")
        up_world = torch.tensor([0., 1., 0.], dtype=points.dtype, device=points.device).expand_as(hips)
        frame_cache = {}

        def body(pelvis_lateral):
            if pelvis_lateral in frame_cache:
                return frame_cache[pelvis_lateral]
            hip_axis, hip_ok = unit(hips)
            shoulder_axis, shoulder_ok = unit(shoulders)
            if pelvis_lateral:
                right = torch.where(hip_ok[:, None], hip_axis, torch.where(
                    shoulder_ok[:, None], shoulder_axis, hip_axis))
                ok = hip_ok | shoulder_ok
            else:
                right = torch.where(shoulder_ok[:, None], shoulder_axis, hip_axis)
                ok = shoulder_ok | hip_ok
            spine, spine_ok = unit(point(points, "neck") - point(points, "pelvis"))
            forward, forward_ok = unit(cross(spine, right))
            alternative, alternative_ok = unit(cross(up_world, right))
            forward = torch.where(forward_ok[:, None], forward, alternative)
            forward_ok = forward_ok | alternative_ok
            up, up_ok = unit(cross(right, forward))
            result = (right, up, forward, ok & spine_ok & forward_ok & up_ok)
            frame_cache[pelvis_lateral] = result
            return result

        margins = {}
        for spec in static["hinge"]:
            a, h, b = (spec["joints"])
            cand = [points[:, pos[j]] for j in (a, h, b)]
            refs = [ref[:, j] for j in (a, h, b)]
            reliable = ((torch.sin(angles(*refs)) > SIN_RELIABLE)
                        & (torch.sin(angles(*cand)) > SIN_RELIABLE)
                        & spec["auth"][frames] & spec["valid"][frames])
            right, up, forward, body_ok = body(spec["knee"])
            parent_axis, parent_ok = unit(cand[0] - cand[1])
            child_axis, child_ok = unit(cand[2] - cand[1])
            bend, bend_ok = unit(child_axis - parent_axis * (child_axis * parent_axis).sum(-1, keepdim=True))
            ok = reliable & body_ok & parent_ok & child_ok & bend_ok
            axes = torch.stack((right, up, forward), dim=1)  # [N, 3, 3]
            proposed_parent = torch.einsum("nij,nj->ni", axes, parent_axis)
            proposed_bend = torch.einsum("nij,nj->ni", axes, bend)
            source_parent, source_bend = spec["parent"][frames], spec["bend"][frames]
            axis_raw = cross(source_parent, proposed_parent)
            sine = torch.linalg.norm(axis_raw, dim=-1)
            cosine = torch.clamp((source_parent * proposed_parent).sum(-1), -1., 1.)
            rotate = sine > 1e-9
            axis = axis_raw * (1.0 / torch.where(rotate, sine, torch.ones_like(sine)))[:, None]
            angle = torch.atan2(sine, cosine)[:, None]
            c, s = torch.cos(angle), torch.sin(angle)
            rotated = (source_bend * c + cross(axis, source_bend) * s
                       + axis * ((axis * source_bend).sum(-1, keepdim=True) * (1.0 - c)))
            transported = torch.where(rotate[:, None], rotated, source_bend)
            alignment = torch.clamp((transported * proposed_bend).sum(-1), -1., 1.)
            limit = (np.deg2rad(spec["tolerance"]) if spec["knee"] else np.pi / 2.)
            margins[spec["column"]] = torch.where(
                ok, limit - torch.arccos(alignment), torch.full_like(sine, np.pi))
        return margins

    def _floor_margins(self, static, points, side_axes, floor_y, foot_scale, segment):
        from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
        from exercise_motion_pkg.fitting.anatomy.playback_references import PLAYBACK_FLOOR_SOLVER_CLEARANCE_METERS
        torch = self._torch
        pos = static["position"]
        limit = PLAYBACK_FLOOR_LIMIT_METERS - PLAYBACK_FLOOR_SOLVER_CLEARANCE_METERS
        out = {}
        for spec in static["floor"]:
            ankle = points[:, pos[spec["ankle"]]]
            foot = points[:, pos[spec["foot"]]]
            axis = side_axes[spec["side"]]
            vertices = _native_shoe_vertices_v3(
                torch, ankle, foot, axis, foot_scale, spec, points.dtype, points.device, segment)
            out[spec["column"]] = (vertices[..., 1].min(dim=1).values - floor_y + limit) / .1
        return out

    # ---- public entry ----------------------------------------------------------------------
    def evaluate(self, center_value, items, subdivisions, side_obs, verify, cpu_reference=None):
        """Rows per item in original order, or None for the caller's CPU path.

        ``cpu_reference`` (shadow mode): the CPU rows the caller will use; they are
        compared and never replaced.
        """
        if self.disabled or self.mode == "cpu":
            return None
        pool = self.holder.get()
        if pool is None:
            return None
        clock = {}
        try:
            from exercise_motion_pkg.gpu_lock import small_gpu_stage_lock

            with small_gpu_stage_lock("coupled_probe_backend", min_free_mib=MIN_FREE_MIB) as lease:
                if not lease.granted:
                    self.stats["fallbackBatches"] += 1
                    self.evidence.event("gpu_probe_batch_fallback", reason="no_free_vram",
                                        freeMib=lease.free_mib)
                    return None
                result = self._evaluate_locked(pool, center_value, items, subdivisions, side_obs,
                                               verify, cpu_reference, clock)
        except _Unsupported as error:
            self.stats["fallbackBatches"] += 1
            self.evidence.event("gpu_probe_batch_fallback", reason=f"unsupported: {error}")
            return None
        except Exception as error:  # device failure, OOM, worker failure: CPU for this solve
            self.disable(f"{type(error).__name__}: {error}")
            return None
        for key, value in clock.items():
            self.stats["seconds"][key] = self.stats["seconds"].get(key, 0.) + value
        return result

    def _evaluate_locked(self, pool, center_value, items, subdivisions, side_obs, verify,
                         cpu_reference, clock):
        if self.uses_sampler:
            return self._evaluate_sampler(pool, center_value, items, subdivisions, side_obs, verify,
                                          cpu_reference, clock)
        return self._evaluate_hybrid(pool, center_value, items, subdivisions, side_obs, verify,
                                     cpu_reference, clock)

    def _evaluate_hybrid(self, pool, center_value, items, subdivisions, side_obs, verify,
                         cpu_reference, clock):
        if side_obs:
            raise _Unsupported("ray exposure overrides stay on the CPU")
        problem = self.problem
        self._init_device()
        torch = self._torch
        static = self._static_for(subdivisions)
        width = static["width"]
        gpu_columns = np.array(sorted(static["columns"]), dtype=int)
        sync = lambda: torch.cuda.synchronize(self._device)
        rows_per_item = [np.asarray(rows, dtype=int) for _, rows in items]
        gpu_rows = [rows[np.isin(rows % width, gpu_columns)] for rows in rows_per_item]
        union = np.unique(np.concatenate(gpu_rows)) if gpu_rows else np.zeros(0, dtype=int)
        if not union.size:
            raise _Unsupported("no rows of the accelerated families")
        # The center is evaluated through the same path so that rows a probe does not move cancel
        # exactly: row = cpu_center + (gpu_trial - gpu_center).
        started = time.perf_counter()
        split_items = ([(center_value, subdivisions, union)]
                       + [(value, subdivisions, rows) for (value, _), rows in zip(items, rows_per_item)])
        parts = pool.evaluate_split([(center_value, subdivisions)], split_items, side_obs,
                                    SKIP_PREFIXES, static["used"])
        clock["cpuFrontEnd"] = time.perf_counter() - started
        if parts is None:
            raise RuntimeError(f"worker front-end failed: {pool.failure}")
        started = time.perf_counter()
        counts = [len(part[1]) for part in parts]
        offsets = np.concatenate(([0], np.cumsum(counts)))
        frames = np.concatenate([part[1] for part in parts]).astype(np.int64)
        points = np.concatenate([part[2] for part in parts])
        axes = {side: np.concatenate([part[3][side] for part in parts]) for side in ("left", "right")}
        clock["pack"] = time.perf_counter() - started
        started = time.perf_counter()
        d_points = torch.as_tensor(points, device=self._device)
        d_frames = torch.as_tensor(frames, device=self._device)
        d_segment = torch.as_tensor(np.repeat(np.arange(len(parts)), counts), device=self._device)
        d_axes = {side: torch.as_tensor(value, device=self._device) for side, value in axes.items()}
        sync()
        clock["h2d"] = time.perf_counter() - started
        started = time.perf_counter()
        wanted = [union] + gpu_rows
        with torch.inference_mode():
            columns = {}
            columns.update(self._hinge_margins(static, d_points, d_frames))
            columns.update(self._floor_margins(static, d_points, d_axes, float(problem.floor),
                                               float(problem.scale), d_segment))
            order = sorted(columns)
            table = torch.stack([columns[c] for c in order])  # [families, N]
            lookup = {c: k for k, c in enumerate(order)}
            row_family, row_flat, row_slot = [], [], []
            for k, rows in enumerate(wanted):
                cols = rows % width
                local = np.searchsorted(parts[k][1], rows // width)
                row_family.append(np.fromiter((lookup[c] for c in cols), dtype=np.int64, count=len(rows)))
                row_flat.append(offsets[k] + local)
            gathered = table[torch.as_tensor(np.concatenate(row_family), device=self._device),
                             torch.as_tensor(np.concatenate(row_flat), device=self._device)]
        sync()
        clock["kernels"] = time.perf_counter() - started
        started = time.perf_counter()
        values = gathered.cpu().numpy()
        clock["d2h"] = time.perf_counter() - started
        started = time.perf_counter()
        if not np.isfinite(values).all():
            raise FloatingPointError("nonfinite GPU rows")
        boundaries = np.cumsum([0] + [len(rows) for rows in wanted])
        center_gpu = values[boundaries[0]:boundaries[1]]
        center_cpu = np.asarray(problem.hard_contract_margins(
            center_value, subdivisions=subdivisions)).ravel()[union]
        results, covered = [], 0
        for k, (rows, mine) in enumerate(zip(rows_per_item, gpu_rows)):
            out = parts[k + 1][0].copy()
            slot = np.flatnonzero(np.isin(rows % width, gpu_columns))
            position = np.searchsorted(union, rows[slot])
            trial = values[boundaries[k + 1]:boundaries[k + 2]]
            out[slot] = center_cpu[position] + (trial - center_gpu[position])
            results.append(out)
            covered += len(slot)
        clock["scatter"] = time.perf_counter() - started
        self.stats["batches"] += 1
        self.stats["probes"] += len(items)
        self.stats["rows"] += sum(len(rows) for rows in rows_per_item)
        self.stats["gpuRows"] += covered
        key = np.asarray(center_value).tobytes() + bytes([subdivisions % 251])
        if cpu_reference is not None:
            self._compare(results, cpu_reference)
        elif key not in self._verified_centers:
            expected = np.asarray(verify()).ravel()
            if not (results[0].shape == expected.shape
                    and np.allclose(results[0], expected, rtol=PARITY_RTOL, atol=PARITY_ATOL)):
                raise FloatingPointError("GPU sentinel mismatch")
            self._verified_centers.add(key)
        return results


    # ---- device sampler path ---------------------------------------------------------------
    def _sampler_static(self, subdivisions, center_plan):
        from exercise_motion_pkg import coupled_gpu_sampling as sampling

        cached = self._sampler_statics.get(subdivisions)
        if cached is not None and cached.signature == center_plan["signature"]:
            return cached
        problem = self.problem
        payload = problem._prepare_evaluation_payload(self._center_for_static)[4]
        cursors = (np.arange(problem.count)[:, None] + np.arange(subdivisions) / subdivisions).ravel()
        static = sampling.SamplerStatic(self._torch, self._device, payload, center_plan, cursors)
        static.cursors = cursors
        self._sampler_statics[subdivisions] = static
        return static

    def _evaluate_sampler(self, pool, center_value, items, subdivisions, side_obs, verify,
                          cpu_reference, clock):
        from exercise_motion_pkg import coupled_gpu_sampling as sampling

        if side_obs:
            raise _Unsupported("ray exposure overrides stay on the CPU")
        problem = self.problem
        self._init_device()
        torch = self._torch
        static = self._static_for(subdivisions)
        width = static["width"]
        gpu_columns = np.array(sorted(static["columns"]), dtype=int)
        rows_per_item = [np.asarray(rows, dtype=int) for _, rows in items]
        gpu_rows = [rows[np.isin(rows % width, gpu_columns)] for rows in rows_per_item]
        union = np.unique(np.concatenate(gpu_rows)) if gpu_rows else np.zeros(0, dtype=int)
        if not union.size:
            raise _Unsupported("no rows of the accelerated families")
        started = time.perf_counter()
        plans = pool.plan_probes([center_value] + [value for value, _ in items])
        clock["plans"] = time.perf_counter() - started
        if plans is None:
            raise RuntimeError(f"worker plan failed: {pool.failure}")
        if isinstance(plans[0], str):
            raise _Unsupported(f"center plan: {plans[0]}")
        prepared = [None if isinstance(plan, str) else plan[1] for plan in plans]
        plans = [plan if isinstance(plan, str) else plan[0] for plan in plans]
        self._center_for_static = center_value
        sampler = self._sampler_static(subdivisions, plans[0])
        reasons = {}
        usable = [0]
        for index, plan in enumerate(plans[1:], 1):
            if isinstance(plan, str):
                reasons[plan] = reasons.get(plan, 0) + 1
            elif plan["signature"] != sampler.signature:
                reasons["contact topology differs from the center"] = reasons.get(
                    "contact topology differs from the center", 0) + 1
            else:
                usable.append(index)
        all_rows = np.unique(np.concatenate(rows_per_item))
        sample_sets = {0: np.unique(all_rows // width)}
        sample_sets.update({i: np.unique(rows_per_item[i - 1] // width) for i in usable[1:]})
        # Query layout per probe: its grid samples, then every probe-independent cursor set a row family
        # samples (regions, foot rays, loop knots), so no consumer samples again on the CPU.
        extras = problem.extra_sample_cursors()
        names = sorted(extras)
        cursor_parts, probe_parts, layout_q = [], [], []
        cursor_at = 0
        for k, i in enumerate(usable):
            parts = [sampler.cursors[sample_sets[i]]] + [extras[name] for name in names]
            bounds_k = []
            for part in parts:
                cursor_parts.append(part)
                probe_parts.append(np.full(len(part), k))
                bounds_k.append((cursor_at, cursor_at + len(part)))
                cursor_at += len(part)
            layout_q.append(bounds_k)
        queries = dict(probe=np.concatenate(probe_parts), cursor=np.concatenate(cursor_parts))
        # Reference material axes depend only on the cursor: gather them from the immutable per-grid and
        # per-set caches instead of re-deriving them for every window's cursor mix.
        extra_local = {name: sampler.local_for(extras[name]) for name in names}
        queries["local"] = {
            side: torch.cat([piece for i in usable for piece in (
                sampler.reference_local[side][torch.as_tensor(sample_sets[i], device=self._device)],
                *[extra_local[name][side] for name in names])])
            for side in ("left", "right")}
        started = time.perf_counter()
        sampled = sampling.sample_probes(sampler, [plans[i] for i in usable], queries)
        torch.cuda.synchronize(self._device)
        clock["gpuSampling"] = time.perf_counter() - started
        probe_ok = sampled["probe_ok"].cpu().numpy()
        if not probe_ok[0]:
            raise _Unsupported("center sample is outside the supported class")
        good = [i for k, i in enumerate(usable) if probe_ok[k]]
        invalid = [i for k, i in enumerate(usable) if not probe_ok[k]]
        if invalid:
            reasons["invalid reach or unsupported branch on device"] = len(invalid)
        # --- constraint rows from the grid samples (no host round trip)
        started = time.perf_counter()
        grid_slices = [layout_q[k][0] for k in range(len(usable))]
        grid_index = np.concatenate([np.arange(a, b) for a, b in grid_slices])
        counts = [b - a for a, b in grid_slices]
        bounds = np.concatenate(([0], np.cumsum(counts)))
        grid_frames = np.concatenate([sample_sets[i] for i in usable])
        grid_probe = np.concatenate([np.full(c, k) for k, c in enumerate(counts)])
        with torch.inference_mode():
            sel = torch.as_tensor(grid_index, device=self._device)
            used = torch.as_tensor(static["used"], device=self._device)
            points = sampled["points"][sel][:, used]
            axes = {side: axis[sel] for side, axis in sampled["axes"].items()}
            frames = torch.as_tensor(grid_frames, device=self._device)
            segment = torch.as_tensor(grid_probe, device=self._device)
            columns = {}
            columns.update(self._hinge_margins(static, points, frames))
            columns.update(self._floor_margins(static, points, axes, float(problem.floor),
                                               float(problem.scale), segment))
            order = sorted(columns)
            table = torch.stack([columns[c] for c in order])
            lookup = {c: k for k, c in enumerate(order)}
            wanted = {0: union}
            wanted.update({i: gpu_rows[i - 1] for i in good if i})
            gathered, layout = [], {}
            cursor = 0
            for i in good:
                rows = wanted[i]
                k = usable.index(i)
                local = np.searchsorted(sample_sets[i], rows // width)
                family = np.fromiter((lookup[c] for c in rows % width), dtype=np.int64, count=len(rows))
                gathered.append(table[torch.as_tensor(family, device=self._device),
                                      torch.as_tensor(bounds[k] + local, device=self._device)])
                layout[i] = (cursor, len(rows))
                cursor += len(rows)
            values = torch.cat(gathered).cpu().numpy()
        clock["gpuRows"] = time.perf_counter() - started
        if not np.isfinite(values).all():
            raise FloatingPointError("nonfinite GPU rows")
        center_gpu = values[layout[0][0]:layout[0][0] + layout[0][1]]
        center_cpu = np.asarray(problem.hard_contract_margins(
            center_value, subdivisions=subdivisions)).ravel()[union]
        # --- CPU-owned rows from the device samples; no worker samples again
        started = time.perf_counter()
        host_points = sampled["points"].cpu().numpy()
        host_axes = {side: axis.cpu().numpy() for side, axis in sampled["axes"].items()}
        host_reach = sampled["reach"].cpu().numpy()
        host_active = sampled["reach_active"].cpu().numpy()
        precomputed_items = []
        for i in ([0] + good[1:] if good[1:] else []):
            k = usable.index(i)
            a, b = layout_q[k][0]
            window = slice(a, b)
            extra = {}
            for n, name in enumerate(names, 1):
                lo, hi = layout_q[k][n]
                extra[name] = (host_points[lo:hi], {side: axis[lo:hi] for side, axis in host_axes.items()},
                               np.ones(hi - lo))
            precomputed_items.append((
                center_value if i == 0 else items[i - 1][0], subdivisions,
                all_rows if i == 0 else rows_per_item[i - 1],
                (host_points[window], {side: axis[window] for side, axis in host_axes.items()},
                 {"margins": host_reach[window], "active": host_active[window]}),
                prepared[i], extra))
        clock["d2h"] = time.perf_counter() - started
        started = time.perf_counter()
        owned = pool.evaluate_precomputed(precomputed_items, side_obs, SKIP_PREFIXES) if precomputed_items else []
        clock["cpuOwnedRows"] = time.perf_counter() - started
        if owned is None:
            raise RuntimeError(f"worker precomputed rows failed: {pool.failure}")
        results = [None] * len(items)
        covered = 0
        if good[1:]:
            owned_center = np.asarray(owned[0])
            center_all = np.asarray(problem.hard_contract_margins(
                center_value, subdivisions=subdivisions)).ravel()[all_rows]
        for position, i in enumerate(good[1:], 1):
            rows = rows_per_item[i - 1]
            at_all = np.searchsorted(all_rows, rows)
            # every row is a trial-minus-center difference of one consistent sampler, added to the CPU center
            out = center_all[at_all] + (np.asarray(owned[position]) - owned_center[at_all])
            slot = np.flatnonzero(np.isin(rows % width, gpu_columns))
            at = np.searchsorted(union, rows[slot])
            start, length = layout[i]
            out[slot] = center_cpu[at] + (values[start:start + length] - center_gpu[at])
            results[i - 1] = out
            covered += len(slot)
        # --- complete probes outside the supported class: the reference hybrid path
        fallback = [i for i in range(1, len(items) + 1) if i not in set(good)]
        duplicate_pairs = 0
        if fallback:
            started = time.perf_counter()
            subset = [items[i - 1] for i in fallback]
            first_rows = rows_per_item[fallback[0] - 1]
            partial = self._evaluate_hybrid(
                pool, center_value, subset, subdivisions, side_obs,
                lambda: selected_rows_cpu(problem, subset[0][0], subdivisions, first_rows),
                None, clock)
            for i, rows in zip(fallback, partial):
                results[i - 1] = rows
            duplicate_pairs = sum(len(np.unique(rows_per_item[i - 1] // width)) for i in fallback)
            clock["fallbackHybrid"] = time.perf_counter() - started
        total_pairs = sum(len(np.unique(rows // width)) for rows in rows_per_item)
        gpu_pairs = sum(len(sample_sets[i]) for i in good[1:])
        stats = self.stats
        stats["batches"] += 1
        stats["probes"] += len(items)
        stats["rows"] += sum(len(rows) for rows in rows_per_item)
        stats["gpuRows"] += covered
        stats["samplerPairsGpu"] = stats.get("samplerPairsGpu", 0) + gpu_pairs
        stats["samplerPairsTotal"] = stats.get("samplerPairsTotal", 0) + total_pairs
        stats["extraSamplePairsGpu"] = stats.get("extraSamplePairsGpu", 0) + (
            sum(len(extras[n]) for n in names) * len(good[1:]))
        stats["duplicateCpuSamplingPairs"] = stats.get("duplicateCpuSamplingPairs", 0) + duplicate_pairs
        stats["fallbackProbes"] = stats.get("fallbackProbes", 0) + len(fallback)
        stats["fallbackReasons"] = {**stats.get("fallbackReasons", {}),
                                    **{k: stats.get("fallbackReasons", {}).get(k, 0) + v
                                       for k, v in reasons.items()}}
        if cpu_reference is not None:
            self._compare(results, cpu_reference)
        elif good[1:]:
            key = np.asarray(center_value).tobytes() + b"sampler" + bytes([subdivisions % 251])
            if key not in self._verified_centers:
                i = good[1]
                rows = rows_per_item[i - 1]
                expected = selected_rows_cpu(problem, items[i - 1][0], subdivisions, rows)
                if not np.allclose(results[i - 1], expected, rtol=PARITY_RTOL, atol=PARITY_ATOL):
                    raise FloatingPointError("GPU sampler sentinel mismatch")
                self._verified_centers.add(key)
        return results

    def _compare(self, results, reference):
        for mine, theirs in zip(results, reference):
            theirs = np.asarray(theirs)
            difference = np.abs(mine - theirs)
            self.stats["maxAbsDifference"] = max(self.stats["maxAbsDifference"],
                                                 float(difference.max(initial=0.)))
            self.stats["signChanges"] += int(np.count_nonzero(np.sign(mine) != np.sign(theirs)))
            self.stats["shadowMismatches"] += int(np.count_nonzero(
                ~np.isclose(mine, theirs, rtol=PARITY_RTOL, atol=PARITY_ATOL)))


class _Unsupported(Exception):
    pass


def selected_rows_cpu(problem, value, subdivisions, rows):
    from exercise_motion_pkg.coupled_parallel_margins import selected_rows_with_ray_exposures

    return np.asarray(selected_rows_with_ray_exposures(problem, value, subdivisions, rows, None)).ravel()[rows]


def _native_shoe_vertices_v3(torch, ankle, foot, side_axis, foot_scale, spec, dtype, device, segment):
    """Float64 port of ``foot_geometry._native_shoe_vertices`` for profile v3+ (26 vertices)."""
    def unit_pair(vector):
        length = torch.linalg.norm(vector, dim=-1, keepdim=True)
        return vector / length, length

    def cross(u, v):
        return torch.linalg.cross(u, v, dim=-1)

    def dot(u, v):
        return (u * v).sum(-1, keepdim=True)

    forward, length = unit_pair(foot - ankle)
    lateral_raw = side_axis - forward * dot(side_axis, forward)
    lateral = lateral_raw / torch.linalg.norm(lateral_raw, dim=-1, keepdim=True)
    up = cross(lateral, forward)
    factor = length / spec["reference_length"]
    heel_local = torch.as_tensor(spec["heel"], dtype=dtype, device=device) * factor
    toe_local = torch.as_tensor(spec["toe"], dtype=dtype, device=device) * factor

    def offset(local):
        return forward * local[..., 0:1] + lateral * local[..., 1:2] + up * local[..., 2:3]

    heel, toe_marker = ankle + offset(heel_local), ankle + offset(toe_local)

    def components(point):
        delta = point - ankle
        return dot(delta, forward), dot(delta, lateral), dot(delta, up)

    heel_f, heel_l, heel_u = components(heel)
    toe_f, toe_l, toe_u = components(toe_marker)
    width = length / spec["reference_length"] * spec["half_width"]
    height = torch.clamp(length * .28, min=foot_scale * .15)
    stations = ((0., -.05, .68, .55), (.60, .12, 1., .72), (1., -.25, .80, .35))
    sole = []
    for fraction, center_height, width_scale, height_scale in stations:
        center = (ankle + forward * (heel_f + (toe_f - heel_f) * fraction)
                  + lateral * (heel_l + (toe_l - heel_l) * fraction)
                  + up * ((heel_u + (toe_u - heel_u) * fraction) + height * (center_height + .60)))
        w, h = lateral * width * width_scale, up * height * height_scale
        top_width = w * .88
        corner2, corner3 = center - w - h, center + w - h
        sole.append((corner2 * .7 + corner3 * .3, corner3 * .7 + corner2 * .3))  # vertices 5, 6
    sole_vector = toe_marker - heel
    sole_length = torch.linalg.norm(sole_vector, dim=-1, keepdim=True)
    sole_forward = sole_vector / torch.clamp(sole_length, min=1e-12)
    sole_side = lateral - sole_forward * dot(lateral, sole_forward)
    sole_side = sole_side / torch.clamp(torch.linalg.norm(sole_side, dim=-1, keepdim=True), min=1e-12)
    sole_up = cross(sole_side, sole_forward)
    # The CPU flips the whole batch it was given (one probe) if any sample is inverted.
    inverted = (dot(sole_up, up)[:, 0] < 0.).to(dtype)
    per_probe = torch.zeros(int(segment.max().item()) + 1, dtype=dtype, device=device)
    per_probe.index_add_(0, segment, inverted)
    sole_up = torch.where((per_probe[segment] > 0.)[:, None], -sole_up, sole_up)
    ankle_height = torch.clamp(dot(ankle - heel, sole_up), min=0.001)
    ankle_lateral = dot(ankle - heel, sole_side)
    section = ((.92, .78), (.55, .96), (-.55, .96), (-.92, .78),
               (-1.00, .42), (-.40, 0.), (.40, 0.), (1.00, .42))
    shaped = ((0., .42, 1.60, .02, 1.0), (.60, .95, .95, .0, 1.0), (1., .74, .50, -.01, .92))
    socket_radius = height * .64
    socket_top = torch.maximum(ankle_height * .55, ankle_height - .50 * socket_radius)
    socket_half_width = torch.minimum(width, .95 * socket_radius)
    socket_crest = ((.86, socket_top - .10 * socket_radius), (.50, socket_top),
                    (-.50, socket_top), (-.86, socket_top - .10 * socket_radius))
    vertices = []
    for ring_index, ((v5, v6), (fraction, width_scale, height_scale, top_inset, welt_scale)) in enumerate(
            zip(sole, shaped)):
        bottom_center = (v5 + v6) * .5
        ring = [None] * 8
        ring[5], ring[6] = v5, v6
        if ring_index == 0:
            for corner, (lateral_scale, vertical) in enumerate(socket_crest):
                ring[corner] = (bottom_center + sole_forward * (sole_length * top_inset)
                                + sole_side * (ankle_lateral + lateral_scale * socket_half_width)
                                + sole_up * vertical)
            for corner in (4, 7):
                lateral_scale = -1. if corner == 4 else 1.
                ring[corner] = (bottom_center
                                + sole_side * (ankle_lateral + lateral_scale * width * width_scale)
                                + sole_up * (.42 * ankle_height * welt_scale))
        else:
            for corner, (lateral_scale, vertical) in enumerate(section):
                if corner in (5, 6):
                    continue
                shift = top_inset if corner < 4 else 0.
                scale = height_scale if corner < 4 else welt_scale
                ring[corner] = (bottom_center + sole_forward * (sole_length * shift)
                                + sole_side * (ankle_lateral + lateral_scale * width * width_scale)
                                + sole_up * (vertical * ankle_height * scale))
        vertices.extend(ring)
    rear_tip = heel + sole_side * ankle_lateral + sole_up * (ankle_height * .45)
    toe_tip = toe_marker + sole_side * ankle_lateral + sole_up * (ankle_height * .11)
    vertices.extend((rear_tip, toe_tip))
    return torch.stack(vertices, dim=1)
