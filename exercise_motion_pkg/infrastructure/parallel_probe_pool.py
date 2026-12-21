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

from exercise_motion_pkg.infrastructure.probe_channel import _receive, _send, launch_worker, overlap_enabled

MINIMUM_PROBES = 16
PARITY_ENV_VAR = 'EXERCISE_MOTION_PROBE_PARITY'


def single_thread_numerics(active):
    """One BLAS thread inside a pooled stage: the pool owns the parallelism (24 BLAS threads made the
    same SciPy trust-region step 2.5-3x slower). No-op when inactive or threadpoolctl is missing."""
    import contextlib
    if not active:
        return contextlib.nullcontext()
    try:
        from threadpoolctl import threadpool_limits
    except ImportError:
        return contextlib.nullcontext()
    return threadpool_limits(limits=1)


def _parity_all_batches():
    return os.environ.get(PARITY_ENV_VAR, '').strip().lower() in {'all', '1', 'true'}


def _results_equal(left, right):
    """Bit-exact equality supporting ragged tuples/lists of arrays from fused probes."""
    if isinstance(left, tuple) and isinstance(right, tuple):
        return len(left) == len(right) and all(_results_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_results_equal(a, b) for a, b in zip(left, right))
    return np.array_equal(left, right)


def _closure_parity_key(evaluate):
    return getattr(evaluate, '__qualname__', None) or type(evaluate).__qualname__


def default_worker_count():
    """``EXERCISE_MOTION_PROBE_WORKERS`` overrides; otherwise half the cores (max 12 with fork, 4 with pipe)."""
    configured = os.environ.get('EXERCISE_MOTION_PROBE_WORKERS')
    if configured not in (None, ''):
        return max(0, int(configured))
    cap = 12 if hasattr(os, 'fork') else 4
    return max(0, min(cap, (os.cpu_count() or 1) // 2))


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
        self._parity_checked = set()
        self._prefer_serial = set()
        self._serial_baseline = {}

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

    def _evaluate_fork(self, evaluate, probe_sets):
        """Zero-copy Linux copy-on-write fork fan-out (no closure pickling)."""
        import pickle
        import selectors

        started = monotonic()
        parity_key = _closure_parity_key(evaluate)
        batch_key = (parity_key, len(probe_sets))
        n_workers = min(self.size, len(probe_sets))
        # Round-robin keeps mixed expensive/cheap probe batches balanced across workers.
        chunks = [np.arange(w, len(probe_sets), n_workers) for w in range(n_workers)]
        chunks = [c for c in chunks if len(c)]
        children = []
        sel = selectors.DefaultSelector()
        buffers = {}
        try:
            for indices in chunks:
                read_fd, write_fd = os.pipe()
                pid = os.fork()
                if pid == 0:
                    # Child process: inherit `evaluate` copy-on-write with zero serialization.
                    try:
                        sel.close()
                        os.close(read_fd)
                        # Close inherited parent read fds from previously forked siblings.
                        for _, prev_rfd, _ in children:
                            try:
                                os.close(prev_rfd)
                            except OSError:
                                pass
                        computing = monotonic()
                        with single_thread_numerics(True):
                            values = [evaluate(*probe_sets[i]) for i in indices]
                        payload = pickle.dumps(('ok', values, monotonic() - computing), protocol=pickle.HIGHEST_PROTOCOL)
                    except BaseException as error:
                        payload = pickle.dumps(('error', repr(error), 0.), protocol=pickle.HIGHEST_PROTOCOL)
                    try:
                        view = memoryview(payload)
                        sent = 0
                        while sent < len(view):
                            sent += os.write(write_fd, view[sent:])
                    finally:
                        try:
                            os.close(write_fd)
                        except OSError:
                            pass
                        os._exit(0)
                os.close(write_fd)
                os.set_blocking(read_fd, False)
                children.append((pid, read_fd, indices))
                buffers[read_fd] = bytearray()
                sel.register(read_fd, selectors.EVENT_READ, data=(pid, indices))

            waiting = monotonic()
            results = [None] * len(probe_sets)
            slowest_compute = 0.
            while sel.get_map():
                for key, _ in sel.select():
                    fd = key.fd
                    while True:
                        try:
                            chunk = os.read(fd, 1 << 20)
                        except BlockingIOError:
                            break
                        if not chunk:
                            sel.unregister(fd)
                            os.close(fd)
                            break
                        buffers[fd].extend(chunk)

            for pid, read_fd, indices in children:
                os.waitpid(pid, 0)
                status, value, compute = pickle.loads(buffers[read_fd])
                if status != 'ok':
                    raise RuntimeError(f'fork worker error: {value}')
                slowest_compute = max(slowest_compute, compute)
                for index, result in zip(indices, value):
                    results[index] = result

            self.stats['waitSeconds'] += monotonic() - waiting
            self.stats['workerComputeSeconds'] += slowest_compute
            batch_no_parity = monotonic() - started
            if _parity_all_batches() or batch_key not in self._parity_checked:
                parity = monotonic()
                with single_thread_numerics(True):
                    serial_first = evaluate(*probe_sets[0])
                parity_elapsed = monotonic() - parity
                if not _results_equal(serial_first, results[0]):
                    raise RuntimeError('fork worker result differs from the serial probe')
                self.stats['paritySeconds'] += parity_elapsed
                self._parity_checked.add(batch_key)
                # Auto-calibrate against the measured full serial batch (call 1):
                # skip per-batch fork whenever copy-on-write page-table duplication
                # does not meaningfully beat serial on this host/RSS.
                baseline = self._serial_baseline.get(batch_key)
                if (baseline is not None
                        and os.environ.get('EXERCISE_MOTION_PROBE_FORCE_FORK', '').strip() != '1'
                        and batch_no_parity >= baseline * 0.90):
                    self._prefer_serial.add(batch_key)
        finally:
            for key in list(sel.get_map().values()):
                try:
                    os.close(key.fd)
                except OSError:
                    pass
                sel.unregister(key.fileobj)
            sel.close()
            for pid, _, _ in children:
                try:
                    os.waitpid(pid, os.WNOHANG)
                except ChildProcessError:
                    pass
        self.stats['batches'] += 1
        self.stats['probes'] += len(probe_sets)
        self.stats['seconds'] += monotonic() - started
        return results

    def evaluate(self, evaluate, probe_sets):
        """Results for every probe set in order, or ``None`` to run them serially."""
        if self.disabled or len(probe_sets) < MINIMUM_PROBES:
            return None
        batch_key = (_closure_parity_key(evaluate), len(probe_sets))
        if batch_key in self._prefer_serial:
            return None
        if (batch_key not in self._serial_baseline
                and os.environ.get('EXERCISE_MOTION_PROBE_FORCE_FORK', '').strip() != '1'):
            # First call for this batch kind runs serially as the exact baseline
            # for fork-vs-serial selection (no single-probe extrapolation bias).
            started = monotonic()
            results = [evaluate(*probes) for probes in probe_sets]
            self._serial_baseline[batch_key] = monotonic() - started
            return results
        if hasattr(os, 'fork'):
            try:
                return self._evaluate_fork(evaluate, probe_sets)
            except Exception as error:
                self.stats['forkFallback'] = repr(error)[:200]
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
            parity_key = _closure_parity_key(evaluate)
            if _parity_all_batches() or parity_key not in self._parity_checked:
                parity = monotonic()
                with single_thread_numerics(True):
                    serial_first = evaluate(*probe_sets[0])
                if not _results_equal(serial_first, results[0]):
                    raise RuntimeError('worker result differs from the serial probe')
                self.stats['paritySeconds'] += monotonic() - parity
                self._parity_checked.add(parity_key)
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



def _run_as_script():
    _worker_main()


if __name__ == "__main__":
    _run_as_script()
