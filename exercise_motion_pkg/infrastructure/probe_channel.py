"""Length-prefixed stdio and launch policy shared by solver probes."""
import os
import pickle
import struct
import subprocess
import sys
from pathlib import Path

_HEADER = struct.Struct('<Q')


def overlap_enabled():
    return os.environ.get('EXERCISE_MOTION_TAIL_OVERLAP', '1') != '0'


def _send(stream, payload):
    data = pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL)
    stream.write(_HEADER.pack(len(data)))
    stream.write(data)
    stream.flush()


def _receive(stream):
    header = stream.read(_HEADER.size)
    if len(header) < _HEADER.size:
        raise EOFError('tail worker closed its channel')
    size, = _HEADER.unpack(header)
    data = stream.read(size)
    if len(data) < size:
        raise EOFError('tail worker closed its channel')
    return pickle.loads(data)


def launch_worker(module, *, single_threaded=False):
    """Start ``python -m module`` with this package importable and stdio as the channel.

    Runs from this package's own parent so ``-m`` cannot resolve a same-named package
    from the caller's working directory.
    """
    root = str(Path(__file__).resolve().parents[2])
    environment = dict(os.environ)
    environment['PYTHONPATH'] = os.pathsep.join(
        [root] + [path for path in sys.path if path and path != root])
    if single_threaded:
        for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
                     'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
            environment[name] = '1'
    return subprocess.Popen([sys.executable, '-m', module], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, env=environment, cwd=root)
