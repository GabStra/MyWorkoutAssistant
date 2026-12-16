"""Evaluate independent finite-difference probes of one pickled closure in worker processes.

The main trajectory solve's composite Jacobians evaluate one section closure at hundreds
of independently perturbed point sets. The probes do not depend on each other, so they are
split across persistent subprocess workers (stdio channel, see ``parallel_tail_jacobian``)
that unpickle the closure once per batch. The first probe of every batch is recomputed in
the parent and must match bit for bit; any mismatch, unpicklable closure, worker error or
budget interruption returns ``None`` so the caller runs the same probes serially.
"""
from __future__ import annotations

import atexit
import os
from time import monotonic

import numpy as np

from .parallel_tail_jacobian import _receive, _send, launch_worker, overlap_enabled

MINIMUM_PROBES = 16


def default_worker_count():
    """``EXERCISE_MOTION_PROBE_WORKERS`` overrides; otherwise half the cores, at most 8."""
    configured = os.environ.get('EXERCISE_MOTION_PROBE_WORKERS')
    if configured not in (None, ''):
        return max(0, int(configured))
    return max(0, min(8, (os.cpu_count() or 1) // 2))


def _worker_main():
    import sys

    import cloudpickle

    channel_in, channel_out = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr  # stray prints must not corrupt the binary channel
    while True:
        try:
            blob, probe_sets = _receive(channel_in)
        except EOFError:
            return
        try:
            loaded = monotonic()
            evaluate = cloudpickle.loads(blob)
            computing = monotonic()
            values = [evaluate(*probes) for probes in probe_sets]
            result = ('ok', values, (computing - loaded, monotonic() - computing))
        except BaseException as error:  # reported; the parent falls back to serial
            result = ('error', repr(error), (0., 0.))
        _send(channel_out, result)


class ProbePool:
    def __init__(self, workers):
        self.size = workers
        self.processes = []
        self.disabled = None if overlap_enabled() and workers > 1 else 'disabled'
        self.stats = {'batches': 0, 'probes': 0, 'seconds': 0., 'reason': None,
                      'dumpSeconds': 0., 'blobBytes': 0, 'sendSeconds': 0., 'waitSeconds': 0.,
                      'workerLoadSeconds': 0., 'workerComputeSeconds': 0., 'paritySeconds': 0.}

    def _disable(self, reason):
        self.disabled = str(reason)[:200]
        self.stats['reason'] = self.disabled
        self.close()

    def close(self):
        processes, self.processes = self.processes, []
        for process in processes:
            try:
                process.stdin.close()
                process.wait(timeout=5)
            except Exception:
                process.kill()

    def evaluate(self, evaluate, probe_sets):
        """Results for every probe set in order, or ``None`` to run them serially."""
        if self.disabled or len(probe_sets) < MINIMUM_PROBES:
            return None
        started = monotonic()
        try:
            import cloudpickle

            try:
                dumping = monotonic()
                blob = cloudpickle.dumps(evaluate)
                self.stats['dumpSeconds'] += monotonic() - dumping
            except Exception as error:  # this closure cannot travel; the pool stays usable
                self.stats['unpicklable'] = repr(error)[:200]
                return None
            while len(self.processes) < self.size:
                self.processes.append(launch_worker(
                    'exercise_motion_pkg.parallel_probe_pool', single_threaded=True))
            chunks = np.array_split(np.arange(len(probe_sets)), self.size)
            sending = monotonic()
            self.stats['blobBytes'] += len(blob) * len(self.processes)
            for process, indices in zip(self.processes, chunks):
                _send(process.stdin, (blob, [probe_sets[i] for i in indices]))
            self.stats['sendSeconds'] += monotonic() - sending
            results = [None] * len(probe_sets)
            waiting = monotonic()
            slowest_load = slowest_compute = 0.
            for process, indices in zip(self.processes, chunks):
                status, value, (load, compute) = _receive(process.stdout)
                if status != 'ok':
                    raise RuntimeError(f'worker error: {value}')
                slowest_load, slowest_compute = max(slowest_load, load), max(slowest_compute, compute)
                for index, result in zip(indices, value):
                    results[index] = result
            self.stats['waitSeconds'] += monotonic() - waiting
            self.stats['workerLoadSeconds'] += slowest_load
            self.stats['workerComputeSeconds'] += slowest_compute
            parity = monotonic()
            if not np.array_equal(evaluate(*probe_sets[0]), results[0]):
                raise RuntimeError('worker result differs from the serial probe')
            self.stats['paritySeconds'] += monotonic() - parity
        except Exception as error:
            self._disable(error)
            return None
        self.stats['batches'] += 1
        self.stats['probes'] += len(probe_sets)
        self.stats['seconds'] += monotonic() - started
        return results


_POOL = None


def shared_pool():
    global _POOL
    if _POOL is None:
        _POOL = ProbePool(default_worker_count())
        atexit.register(_POOL.close)
    return _POOL


if __name__ == '__main__':
    _worker_main()
