"""Stage boundary + content-addressed cache. A stage is a pure function of its input digest."""
from __future__ import annotations

import inspect
import pickle
import resource
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .contracts import digest


@dataclass(frozen=True)
class Stage:
    name: str
    fn: Callable[..., Any]
    version: str = "1"

    def code_id(self) -> str:
        try:
            src = inspect.getsource(inspect.getmodule(self.fn))
        except (TypeError, OSError):  # interactive/lambda: key on the function body only
            src = inspect.getsource(self.fn) if hasattr(self.fn, "__code__") else repr(self.fn)
        mod = inspect.getmodule(self.fn)
        pkg = Path(mod.__file__).parent if getattr(mod, "__file__", None) else None
        helpers = [f.read_text() for f in sorted(pkg.glob("*.py"))] if pkg else []  # sibling helpers invalidate too
        return digest(self.name, self.version, src, helpers)


@dataclass
class Receipt:
    stage: str
    key: str
    hit: bool
    seconds: float
    peak_rss_kib: int


class StageRunner:
    """Runs stages in order, caching by (code id, input digest). Records receipts."""

    def __init__(self, cache_dir: Path):
        self.dir = Path(cache_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.receipts: list[Receipt] = []

    def run(self, stage: Stage, *inputs: Any, **settings: Any) -> Any:
        key = digest(stage.code_id(), list(inputs), settings)
        path = self.dir / f"{stage.name}-{key[:24]}.pkl"
        t0 = time.perf_counter()
        hit = path.exists()
        if hit:
            out = pickle.loads(path.read_bytes())
        else:
            out = stage.fn(*inputs, **settings)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(pickle.dumps(out))
            tmp.replace(path)
        self.receipts.append(Receipt(stage.name, key, hit, time.perf_counter() - t0,
                                     resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
        return out
