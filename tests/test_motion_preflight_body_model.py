"""The paid/GPU pipeline must fail early when SMPL conversion is unavailable."""

import importlib.metadata

import pytest
from exercise_motion_pkg import runtime_preflight as runtime


def test_preflight_reports_missing_smplx_before_feco_or_generation(monkeypatch):
    real_version = importlib.metadata.version
    def version(name):
        if name == 'smplx':
            raise importlib.metadata.PackageNotFoundError(name)
        return real_version(name)
    monkeypatch.setattr(runtime.importlib.metadata, 'version', version)
    monkeypatch.setattr(runtime, '_renderer', lambda: None)
    monkeypatch.setattr(runtime, '_landmarks', lambda: None)
    monkeypatch.setattr(runtime, '_body_model', lambda: None)
    with pytest.raises(runtime.MotionRuntimeError, match='smplx'):
        runtime.check_runtime(scene=False, pose=False, youtube=False, bake=True)
