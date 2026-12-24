"""Where the local detector weights are. Ultralytics downloads a model it cannot find, so resolve it first."""

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def local_weights(name: str) -> str:
    """``name`` in the checkout or the ultralytics weights folder, never the working directory or a download."""
    from ultralytics.utils import SETTINGS

    places = (_ROOT / name, Path(SETTINGS["weights_dir"]) / name)  # an absolute ``name`` stays as it is
    for path in places:
        if path.is_file():
            return str(path)
    raise FileNotFoundError(f"model weights missing, and they are not downloaded; put them at {places[0]}")
