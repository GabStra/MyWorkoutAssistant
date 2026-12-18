import os
import socket
from pathlib import Path

import pytest
from exercise_motion_pkg import youtube

pytestmark = pytest.mark.skipif(os.name == 'nt', reason='Linux process lookup')


def test_listener_lookup_finds_real_owned_socket():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        assert os.getpid() in youtube._netstat_listener_pids_for_port(listener.getsockname()[1])


def test_stop_rejects_other_project_server(monkeypatch, tmp_path):
    expected = tmp_path / 'project-a' / 'llama-server'
    model = tmp_path / 'project-a' / 'model.gguf'
    monkeypatch.setattr(youtube, '_netstat_listener_pids_for_port', lambda port: [123])
    monkeypatch.setattr(youtube, '_process_command_line_for_pid', lambda pid: 'llama-server --model model.gguf')
    monkeypatch.setattr(youtube, '_is_local_project_llama_process', lambda *args, **kwargs: False)
    monkeypatch.setattr(youtube, '_terminate_process_for_gpu_exclusive_phase', lambda pid: pytest.fail('must not stop another project'))
    assert youtube.stop_llama_cpp_servers_for_base_url('http://127.0.0.1:8090', expected_command=str(expected), expected_model=str(model)) == []


def test_process_identity_requires_exact_project_executable_and_model(monkeypatch, tmp_path):
    import psutil
    root = tmp_path / 'llama.cpp'
    wrapper = root / 'llama-server'
    model = tmp_path / 'model.gguf'
    class Process:
        def __init__(self, pid): pass
        def exe(self): return str(root / 'bin' / 'llama-server')
        def cmdline(self): return [self.exe(), '-m', str(model)]
    monkeypatch.setattr(psutil, 'Process', Process)
    assert youtube._is_local_project_llama_process(123, expected_command=str(wrapper), expected_model=str(model))
    assert not youtube._is_local_project_llama_process(123, expected_command=str(tmp_path / 'other' / 'llama-server'), expected_model=str(model))
    assert not youtube._is_local_project_llama_process(123, expected_command=str(wrapper), expected_model=str(tmp_path / 'other.gguf'))


def test_remote_endpoint_never_stops_a_local_listener(monkeypatch):
    monkeypatch.setattr(youtube, '_netstat_listener_pids_for_port', lambda port: pytest.fail('remote URL must not inspect local listeners'))
    assert youtube.stop_llama_cpp_servers_for_base_url('http://example.org:8090', expected_command='/x/llama-server', expected_model='/x/model.gguf') == []
