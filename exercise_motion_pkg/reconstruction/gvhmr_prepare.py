"""Single-use, wave-scoped GVHMR preparation. Never submits speculative GPU work."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import uuid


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

    def start(self, build_command):
        self.image_id = _image_id(self.image)
        self.temp = tempfile.TemporaryDirectory(dir=self.root, prefix='.prep-')
        stage = Path(self.temp.name)
        self.inputs, self.outputs = stage/'input', stage/'output'
        self.inputs.mkdir()
        self.outputs.mkdir()
        args = build_command(input_video=self.inputs/'placeholder.mp4',
            output_root=self.outputs, export_script=Path(__file__).resolve().parents[1] / 'gvhmr_pkl_export.py',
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
                    self.process.wait(timeout=5)
        if self.temp:
            self.temp.cleanup()
            self.temp = None

    def run(self, video, root, static, timeout, stdout, stderr):
        stage = self.inputs.parent
        shutil.copyfile(video, self.inputs/video.name)
        try:
            from ..reconstruction_runner import wait_for_container
            self.process.stdin.write(json.dumps(dict(file=video.name, static=static)).encode()+b'\n')
            self.process.stdin.close()
            wait_for_container(self.process, self.name, timeout)
            if self.process.returncode == 0:
                for folder in ('demo', video.stem):
                    shutil.copytree(self.outputs/folder, root/folder, dirs_exist_ok=True)
            return self.process.returncode
        finally:
            if stage.exists():
                for path, target in [(stage/'out', stdout), (stage/'err', stderr)]:
                    target.write(path.read_text(encoding='utf8', errors='replace'))


def start_for_wave(items, build_command):
    if os.environ.get('EXERCISE_MOTION_GVHMR_PREPARE') != '1' or len(items) != 1:
        return None
    from ..infrastructure.gpu_lock import exclusive_gpu_device
    request = items[0].request
    if (not request.use_reconstruction_docker or request.use_warm_gvhmr_worker
            or request.motion_reconstruction_backend != 'gvhmr'
            or request.shared_llama_server or exclusive_gpu_device() is not None
            or not request.pre_reconstruction_source_validation):
        return None
    job = PreparedJob(request)
    try:
        job.root.mkdir(parents=True, exist_ok=True)
        job.start(build_command)
        return job
    except (OSError, subprocess.SubprocessError, RuntimeError):
        job.close()
        return None


def claim(video, output, image, gpus, shm):
    from ..infrastructure.gpu_lock import exclusive_gpu_device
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
