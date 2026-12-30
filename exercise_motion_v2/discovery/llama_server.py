"""Reuse a healthy local llama-server or start one with the settings the vision model was validated with.

The values port legacy's ``llama_defaults``. ``--image-min-tokens`` is the one that changes judgement: without
it Qwen-VL answers review questions from a few hundred tokens per image. On two GPUs the whole model, vision
encoder included, runs on the second card: reviews overlap reconstruction, which needs all of the first. Every
run on the machine shares that server; whoever started it stops it, after the others have finished with it.
A batch may also keep a peer server (same model and settings) whole on the second card; ``slot`` uses it only
while the first server is stopped.
"""
from __future__ import annotations

import atexit
import base64
import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Sequence
from urllib.parse import urlparse

from .. import cache, resources
from .model import ClientError
from .reply import extract_json

REPOSITORY = Path(__file__).resolve().parents[2]
PARALLEL = 4
SETTINGS = ["--jinja", "--parallel", str(PARALLEL), "--ctx-size", str(16384 * PARALLEL), "--batch-size", "1024",
            "--ubatch-size", "512", "--flash-attn", "on", "--cache-type-k", "q8_0", "--cache-type-v", "q8_0",
            "--reasoning", "off", "--reasoning-format", "none", "--reasoning-budget", "0",
            "--image-min-tokens", "1024", "--image-max-tokens", "2048", "--mtmd-batch-max-tokens", "1024",
            "--cont-batching"]
LOAD_TIMEOUT_S = 300.0
PEER_ENV = "MWA_LLAMA_PEER"  # url of the batch's second server; children inherit it
USERS_WAIT_S = 3600.0  # how long a server's owner waits for other runs before stopping it anyway


def chat(url: str, prompt: str, images: Sequence[bytes], timeout_s: float, schema: dict | None = None,
         name: str = "reply") -> str:
    """One deterministic completion constrained to JSON, optionally to one schema, from ``url`` or its peer
    (``slot``). Raises ``ClientError``."""
    data = json.dumps(_body(prompt, images, schema, name)).encode()
    with slot(url) as server:
        request = urllib.request.Request(server.rstrip("/") + "/v1/chat/completions", data,
                                         {"Content-Type": "application/json"})
        try:
            with resources.timed("model_request"), urllib.request.urlopen(request, timeout=timeout_s) as response:
                return json.load(response)["choices"][0]["message"]["content"]
        except (urllib.error.URLError, TimeoutError, OSError, KeyError, IndexError, ValueError) as exc:
            raise ClientError(str(exc)) from exc


def _body(prompt: str, images: Sequence[bytes], schema: dict | None, name: str) -> dict:
    # Text before images lets prefix-caching engines (basalt) reuse shared instructions across calls.
    content = [{"type": "text", "text": prompt}]
    content += [{"type": "image_url", "image_url": {"url": "data:image/{};base64,{}".format(
        "png" if image.startswith(b"\x89PNG") else "jpeg", base64.b64encode(image).decode())}} for image in images]
    shape = ({"type": "json_schema", "json_schema": {"name": name, "schema": schema}} if schema
             else {"type": "json_object"})
    return {"messages": [{"role": "user", "content": content}], "temperature": 0, "top_p": 1, "top_k": 1,
            "reasoning_effort": "none", "reasoning_budget": 0, "response_format": shape}


def _served(url: str) -> list | None:
    """What answers at ``url``: the model and build it reports, the model files and the launch settings.
    ``None`` when the server does not say, so nothing is read from or written to the cache."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/props", timeout=3) as response:
            props = json.load(response)
        model = str(props["model_path"])
        files = [[Path(path).name, Path(path).stat().st_size, Path(path).stat().st_mtime_ns] if Path(path).is_file()
                 else [Path(path).name] for path in (model, _model_files()[1])]
        return [Path(model).name, props.get("build_info"), files, SETTINGS]
    except (urllib.error.URLError, OSError, KeyError, TypeError, ValueError):
        pass
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/v1/models", timeout=3) as response:
            data = json.load(response).get("data") or []
        entry = data[0]
        model_id = str(entry["id"])
        meta = [BASALT_MODEL.name, BASALT_MODEL.stat().st_size, BASALT_MODEL.stat().st_mtime_ns] if BASALT_MODEL.is_file() else [model_id]
        return [model_id, entry.get("owned_by"), [meta], ["reasoning_effort=none", "reasoning_budget=0"]]
    except (urllib.error.URLError, OSError, KeyError, IndexError, TypeError, ValueError):
        return None


def _complete(reply: str, schema: dict) -> bool:
    """Only a reply holding everything asked for is kept; a cut or malformed one is asked again."""
    data = extract_json(reply)
    return isinstance(data, dict) and all(key in data for key in schema.get("required", ()))


def cached_chat(url: str, prompt: str, images: Sequence[bytes], timeout_s: float, schema: dict, name: str) -> str:
    """``chat`` whose complete replies are reused by every run that sends the same request to the same model."""
    peer = os.environ.get(PEER_ENV)
    served = _served(url) or (_served(peer) if peer else None)  # the peer runs the same model and settings
    if served is None:
        return chat(url, prompt, images, timeout_s, schema, name)
    path = cache.entry("answers", "reply.json", served, _body(prompt, images, schema, name))
    try:
        return json.loads(path.read_text(encoding="utf-8"))["reply"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    reply = chat(url, prompt, images, timeout_s, schema, name)
    if _complete(reply, schema):
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f"{path.name}.{uuid.uuid4().hex}.part")
        partial.write_text(json.dumps({"reply": reply}), encoding="utf-8")
        partial.replace(path)
    return reply


BASALT_BIN = Path(os.environ.get("MWA_BASALT_BIN") or Path.home() / ".local/bin/basalt-serve")
BASALT_MODEL = Path(os.environ.get("MWA_BASALT_MODEL") or Path.home() / ".local/share/basalt-ada/models/Qwen4-35B-A3B-NVFP4.basalt")
BASALT_URL = "http://127.0.0.1:8095"
LLAMA_URL = "http://127.0.0.1:8090"


def basalt_available() -> bool:
    return BASALT_BIN.is_file() and BASALT_MODEL.is_file()


def default_url() -> str:
    """Default vision/LLM endpoint: basalt-serve overlap (Qwen4-35B-A3B-NVFP4) when installed, else llama-server."""
    return BASALT_URL if basalt_available() else LLAMA_URL


def _is_basalt_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.port == 8095 and parsed.hostname in ("127.0.0.1", "localhost") and basalt_available()


class LlamaCppClient:
    """``chat`` bound to one server and one reply schema."""

    def __init__(self, schema: dict, base_url: str | None = None):
        self.schema, self.url = schema, base_url or default_url()

    def at(self, url: str) -> "LlamaCppClient":
        return self if url == self.url else LlamaCppClient(self.schema, url)

    def shaped(self, schema: dict) -> "LlamaCppClient":
        """The same server, constrained to another reply."""
        return LlamaCppClient(schema, self.url)

    def ask(self, prompt: str, images: Sequence[bytes], timeout_s: float) -> str:
        return cached_chat(self.url, prompt, images, timeout_s, self.schema, "review")


def healthy(url: str) -> bool:
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/health", timeout=3) as response:
            if response.status != 200:
                return False
            data = json.loads(response.read().decode("utf-8", "ignore") or "{}")
            return not (isinstance(data, dict) and (data.get("loading") is True or data.get("loaded") is False))
    except (urllib.error.URLError, OSError, ValueError):
        return False


def peer_url(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.hostname}:{parsed.port + 1}"


def spare_url(url: str) -> str:
    """A local url with a free port above ``url``'s and its peer's; empty when there is none."""
    parsed = urlparse(url)
    for port in range(parsed.port + 2, parsed.port + 22, 2):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
        return f"{parsed.scheme}://{parsed.hostname}:{port}"
    return ""


def _locks(url: str) -> list:
    stem = f"mwa-llama-{hashlib.sha256(url.encode()).hexdigest()[:8]}"
    return [open(Path(tempfile.gettempdir()) / f"{stem}-{n}.lock", "a") for n in range(PARALLEL)]


def _try_lock(handle) -> bool:
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


@contextlib.contextmanager
def slot(url: str):
    """The server to send one request to, holding one of its slots across every process so none times out in the
    queue: ``url``, or the batch's peer while ``url`` is stopped. A full ``url`` is waited for: it answers several
    times faster than the peer."""
    peer = os.environ.get(PEER_ENV)
    handles = {server: _locks(server) for server in (url, peer) if server}
    try:
        while True:
            for server, locks in handles.items():
                if server != url and healthy(url):
                    continue
                for handle in locks:
                    if not _try_lock(handle):
                        continue
                    if peer and not healthy(server):
                        fcntl.flock(handle, fcntl.LOCK_UN)
                        break
                    yield server
                    return
            if peer and not healthy(peer) and not healthy(url):
                yield url  # nothing to wait for: the request fails and reports why
                return
            time.sleep(0.05)
    finally:
        for locks in handles.values():
            for handle in locks:
                handle.close()


@contextlib.contextmanager
def drained(url: str):
    """No request is in flight on ``url`` and none starts, so its server can be stopped."""
    handles = _locks(url)
    try:
        for handle in handles:
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        for handle in handles:
            handle.close()


def _gpus() -> int:
    try:
        out = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=15, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    return sum(line.startswith("GPU ") for line in out.splitlines())


def movable(url: str) -> bool:
    """Whether this machine can place a server of its own for ``url``, and stop it between two cards."""
    return urlparse(url).hostname in ("127.0.0.1", "localhost") and _gpus() > 1


def _model_files() -> tuple[str, str]:
    models = REPOSITORY / "models/Qwen3.5-9B-Q6_K"
    return (os.environ.get("EXERCISE_MOTION_LLAMA_CPP_MODEL") or str(models / "Qwen3.5-9B-Q6_K.gguf"),
            os.environ.get("EXERCISE_MOTION_LLAMA_CPP_MMPROJ") or str(models / "mmproj-BF16.gguf"))


def command(port: int, card: int | None = None) -> list[str]:
    """Server command line. ``EXERCISE_MOTION_LLAMA_CPP_{SERVER_COMMAND,MODEL,MMPROJ}`` override the files."""
    newer = REPOSITORY / "tools/llama.cpp/b13435/llama-server"
    binary = os.environ.get("EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND") or str(
        newer if newer.is_file() else REPOSITORY / "tools/llama.cpp/llama-server")
    model, mmproj = _model_files()
    # Two cards: all of it on the second, image encoder included, so the reconstruction card stays free. (Encoding
    # is slower there, but the encoder's 1.4 GB on the first card made reconstruction run out of memory.)
    # One card: let llama.cpp fit around whatever else is loaded.
    placement = ["-ngl", "99", "--device", "CUDA1", "--mmproj-device", "CUDA1"] if _gpus() > 1 else []
    if card is not None:  # nothing else runs on it meanwhile
        placement = ["-ngl", "99", "--device", f"CUDA{card}", "--mmproj-device", f"CUDA{card}"]
    return [binary, "-m", model, "--mmproj", mmproj, "--host", "127.0.0.1", "--port", str(port),
            *SETTINGS, *placement]


@contextlib.contextmanager
def serving(url: str, log: Path | None = None, card: int | None = None):
    """A healthy server at ``url`` for the duration. Only a server started here is stopped."""
    parsed = urlparse(url)
    process = None
    lock = Path(tempfile.gettempdir()) / f"mwa-llama-start-{parsed.port}.lock"
    with open(Path(tempfile.gettempdir()) / f"mwa-llama-users-{parsed.port}.lock", "a") as users:
        fcntl.flock(users, fcntl.LOCK_SH)  # before the health check: an owner stopping the server is waited for
        with open(lock, "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)  # two launchers must not both start one
            # A review process of a phased batch must not start its own server while the peer serves for it.
            peer = os.environ.get(PEER_ENV)
            covered = card is None and peer and healthy(peer)
            if not healthy(url) and not covered and parsed.hostname in ("127.0.0.1", "localhost"):
                process = _start(url, parsed.port, log or Path(tempfile.gettempdir()) / f"mwa-llama-{parsed.port}.log",
                                 card)
        try:
            yield
        finally:
            if process is not None:
                _wait_for_other_users(users)
                _stop(process)


def _wait_for_other_users(users) -> None:
    """Give up this run's share of the server and wait until it can be held alone."""
    fcntl.flock(users, fcntl.LOCK_UN)
    deadline = time.monotonic() + USERS_WAIT_S
    while not _try_lock(users) and time.monotonic() < deadline:
        time.sleep(0.5)


def _start(url: str, port: int, log: Path, card: int | None = None) -> subprocess.Popen:
    environment = {**os.environ, "CUDA_DEVICE_ORDER": "PCI_BUS_ID"}
    environment.pop("CUDA_VISIBLE_DEVICES", None)  # the callers pin themselves to one card; the server uses both
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(BASALT_BIN), "overlap-motion"] if _is_basalt_url(url) else command(port, card)
    with open(log, "ab") as stream:
        # An owner that is killed runs no cleanup: the kernel stops its server, which would keep the card full.
        watched = [setpriv, "--pdeathsig", "TERM", "--"] if (setpriv := shutil.which("setpriv")) else []
        process = subprocess.Popen(watched + cmd, cwd=REPOSITORY, stdout=stream, stderr=subprocess.STDOUT,
                                   env=environment, start_new_session=True)
    atexit.register(_stop, process)
    deadline = time.monotonic() + LOAD_TIMEOUT_S
    while not healthy(url):
        if process.poll() is not None or time.monotonic() > deadline:
            _stop(process)
            raise ClientError(f"llama-server did not become healthy; see {log}")
        time.sleep(1)
    return process


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()  # its GPU memory is free only once it has exited
    atexit.unregister(_stop)
