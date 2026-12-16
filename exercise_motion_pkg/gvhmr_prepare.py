"""Single-use, wave-scoped GVHMR preparation. Never submits speculative GPU work."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid


def _serve_once():
    # Inside the same image, cwd and Python path as the ordinary bridge.
    import select
    start = time.monotonic()
    import gvhmr_inference
    from tools.demo import demo  # noqa: F401
    import torch

    imported = time.monotonic()
    # Read-only page-cache hints, not an alternate checkpoint loader. Never
    # instantiate models early or perturb RNG order or tensor placement.
    for name in ('vitpose/vitpose-h-multi-coco.pth', 'hmr2/epoch=10-step=25000.ckpt'):
        path = Path('inputs/checkpoints') / name
        if path.is_file():
            with path.open('rb') as stream:
                while stream.read(4 << 20):
                    pass
    if torch.cuda.is_initialized():
        raise RuntimeError('Unexpected CUDA initialization during CPU preparation')
    print('GVHMR_CPU_PREPARE', imported-start, time.monotonic()-imported, flush=True)
    Path('/output/.prepared').touch()
    if not select.select([sys.stdin], [], [], 1200)[0]:
        return
    line = sys.stdin.readline()
    if not line:
        return
    job = json.loads(line)
    video = Path('/input') / job['file']
    sys.argv = ['/mwa/gvhmr_inference.py', '--video', str(video), '--output_root', '/output/demo']
    if job['static']:
        sys.argv.append('-s')
    gvhmr_inference.main()
    # Load the serialized prediction through the real exporter in this
    # interpreter. Re-importing torch in a second process is pure startup.
    import gvhmr_pkl_export
    sys.argv = ['/mwa/gvhmr_pkl_export.py', '--results',
                f'/output/demo/{video.stem}/hmr4d_results.pt', '--output-pkl',
                f'/output/{video.stem}/reconstruction_output.pkl']
    gvhmr_pkl_export.main()


_lock = threading.Lock()
_pending = {}


def _image_id(name):
    return subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', name],
                                   timeout=8, text=True, stderr=subprocess.DEVNULL).strip()


class PreparedJob:
    def __init__(self, request):
        self.root = Path(request.workspace).resolve()
        self.image = request.reconstruction_docker_image
        self.gpus = request.reconstruction_docker_gpus
        self.shm = request.reconstruction_docker_shm_size
        self.name = 'mwa-prep-' + uuid.uuid4().hex
        self.process = None
        self.temp = None

    def start(self):
        from .gvhmr_runner import build_gvhmr_command
        self.image_id = _image_id(self.image)
        self.temp = tempfile.TemporaryDirectory(dir=self.root, prefix='.prep-')
        stage = Path(self.temp.name)
        self.inputs, self.outputs = stage/'input', stage/'output'
        self.inputs.mkdir()
        self.outputs.mkdir()
        args = build_gvhmr_command(input_video=self.inputs/'placeholder.mp4',
            output_root=self.outputs, export_script=Path(__file__).with_name('gvhmr_pkl_export.py'),
            docker_image=self.image_id, docker_gpus=self.gpus, docker_shm_size=self.shm,
            docker_container_name=self.name, static_camera=True)
        self.command = [*args[:-3], 'python', '-u', '/mwa/gvhmr_prepare.py']
        self.command.insert(2, '-i')
        with (stage/'out').open('wb') as out, (stage/'err').open('wb') as err:
            self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=out, stderr=err)
        with _lock:
            _pending[self.name] = self

    def close(self):
        with _lock:
            _pending.pop(self.name, None)
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.stdin.close()
                self.process.wait(timeout=2)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                try:
                    subprocess.run(['docker', 'rm', '-f', self.name], timeout=20,
                                   capture_output=True, check=False)
                except (OSError, subprocess.TimeoutExpired):
                    pass
                finally:
                    self.process.kill()
                    self.process.wait()
        if self.temp:
            self.temp.cleanup()
            self.temp = None

    def run(self, video, root, static, timeout, stdout, stderr):
        stage = self.inputs.parent
        shutil.copyfile(video, self.inputs/video.name)
        try:
            self.process.communicate(json.dumps(dict(file=video.name, static=static)).encode()+b'\n',
                                     timeout=timeout)
            if self.process.returncode == 0:
                for folder in ('demo', video.stem):
                    shutil.copytree(self.outputs/folder, root/folder, dirs_exist_ok=True)
            return self.process.returncode
        except subprocess.TimeoutExpired as exc:
            self.close()
            raise TimeoutError('Prepared GVHMR job exceeded reconstruction budget') from exc
        finally:
            if stage.exists():
                for path, target in [(stage/'out', stdout), (stage/'err', stderr)]:
                    target.write(path.read_text(encoding='utf8', errors='replace'))


def start_for_wave(items):
    if os.environ.get('EXERCISE_MOTION_GVHMR_PREPARE') != '1' or len(items) != 1:
        return None
    from .gpu_lock import exclusive_gpu_device
    request = items[0].request
    if (not request.use_reconstruction_docker or request.use_warm_gvhmr_worker
            or request.motion_reconstruction_backend != 'gvhmr'
            or request.shared_llama_server or exclusive_gpu_device() is not None
            or not request.pre_reconstruction_source_validation):
        return None
    job = PreparedJob(request)
    try:
        job.root.mkdir(parents=True, exist_ok=True)
        job.start()
        return job
    except (OSError, subprocess.SubprocessError, RuntimeError):
        job.close()
        return None


def claim(video, output, image, gpus, shm):
    from .gpu_lock import exclusive_gpu_device
    with _lock:
        for name, job in _pending.items():
            if ((image, gpus, shm) == (job.image, job.gpus, job.shm)
                    and video.resolve().is_relative_to(job.root)
                    and output.resolve().is_relative_to(job.root)
                    and (job.outputs/'.prepared').is_file() and job.process.poll() is None
                    and exclusive_gpu_device() is None):
                try:
                    if _image_id(image) == job.image_id:
                        return _pending.pop(name)
                except (OSError, subprocess.SubprocessError):
                    return None
    return None


if __name__ == '__main__':
    _serve_once()
