"""Overlap the structural-tail Jacobian with the local Jacobian in a helper process.

``solve_trajectory`` builds each Jacobian from a local section and an independent tail
section that read the same iterate. When the tail is expensive (the native contact
reach constraint re-samples playback for every finite-difference probe) it can run in a
second process while the parent computes the local section, hiding it entirely.

The worker is a plain subprocess speaking length-prefixed pickles over its stdio, so it
never re-imports a caller's ``__main__`` (a spawn pool would re-run any driver script
that lacks a ``__main__`` guard). The first Jacobian runs both paths and compares them;
any mismatch, worker failure or tail too cheap to matter turns the overlap off, so the
serial result is always what the solver sees when the overlap cannot prove itself equal.
"""
from __future__ import annotations

import os
import pickle
import struct
import subprocess
import sys
from pathlib import Path
from time import monotonic

import numpy as np

MINIMUM_OVERLAP_SECONDS = 0.5
from exercise_motion_pkg.infrastructure.probe_channel import _HEADER, _receive, _send, launch_worker, overlap_enabled


def _worker_main():
    import cloudpickle

    channel_in, channel_out = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr  # stray prints must not corrupt the binary channel
    while True:
        try:
            blob, values = _receive(channel_in)
        except EOFError:
            return
        try:
            result = ('ok', cloudpickle.loads(blob)(values))
        except BaseException as error:  # reported to the parent, which falls back to serial
            result = ('error', repr(error))
        _send(channel_out, result)


class TailJacobianOverlap:
    """Compute ``(local, tail)`` with the tail overlapped when it is proven worthwhile."""

    def __init__(self, tail_jacobian):
        self.tail = tail_jacobian
        self.mode = 'probe' if overlap_enabled() else 'off'
        self.process = None
        self.stats = {'mode': self.mode, 'serialTailSeconds': None,
                      'overlappedCalls': 0, 'waitSeconds': 0., 'reason': None}

    def _disable(self, reason):
        self.mode = 'off'
        self.stats.update(mode='off', reason=str(reason)[:200])
        self.close()

    def _submit(self, values):
        try:
            import cloudpickle

            if self.process is None:
                self.process = launch_worker('exercise_motion_pkg.parallel_tail_jacobian')
            _send(self.process.stdin,
                  (cloudpickle.dumps(self.tail), np.array(values, dtype=float)))
            return True
        except Exception as error:
            self._disable(f'submit failed: {error!r}')
            return False

    def _collect(self):
        started = monotonic()
        try:
            status, value = _receive(self.process.stdout)
        except Exception as error:
            self._disable(f'collect failed: {error!r}')
            return None
        self.stats['waitSeconds'] += monotonic() - started
        if status != 'ok':
            self._disable(f'worker error: {value}')
            return None
        return value

    def evaluate(self, local_jacobian, values):
        submitted = self.mode != 'off' and self._submit(values)
        local = local_jacobian(values)
        if not submitted:
            return local, self.tail(values)
        if self.mode == 'probe':
            started = monotonic()
            serial = self.tail(values)
            self.stats['serialTailSeconds'] = monotonic() - started
            offloaded = self._collect()
            if offloaded is None:
                return local, serial
            if (offloaded.shape != serial.shape or (offloaded != serial).nnz):
                self._disable('worker result differs from the serial tail')
            elif self.stats['serialTailSeconds'] < MINIMUM_OVERLAP_SECONDS:
                self._disable('tail cheaper than the overlap threshold')
            else:
                self.mode = 'overlap'
                self.stats['mode'] = 'overlap'
            return local, serial
        offloaded = self._collect()
        if offloaded is None:
            return local, self.tail(values)
        self.stats['overlappedCalls'] += 1
        return local, offloaded

    def close(self):
        process, self.process = self.process, None
        if process is None:
            return
        try:
            process.stdin.close()
            process.wait(timeout=5)
        except Exception:
            process.kill()



def _run_as_script():
    _worker_main()


if __name__ == "__main__":
    _run_as_script()
