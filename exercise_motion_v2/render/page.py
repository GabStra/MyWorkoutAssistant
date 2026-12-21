"""HTML assembler for the v2 viewer: payload + importmap + the module entry point. Pure (string in/out)."""
from __future__ import annotations

import json
from pathlib import Path

ASSETS = Path(__file__).parent / "assets"


def build_page(payload: dict, three_module_url: str, assets_url: str | None = None) -> str:
    """Self-describing page. ``three_module_url`` must be a URL the browser may load (file:// is fine
    with --allow-file-access-from-files, or a data: URL as the legacy preview uses)."""
    base = (assets_url or ASSETS.as_uri()).rstrip("/")
    importmap = json.dumps({"imports": {"three": three_module_url}})
    data = json.dumps(payload).replace("</", "<\\/")  # keep the JSON from closing the script tag
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"><title>loading</title></head><body>'
        '<canvas id="c" width="560" height="560"></canvas>'
        f'<script type="importmap">{importmap}</script>'
        f"<script>window.__payload = {data};</script>"
        f'<script type="module" src="{base}/main.js"></script></body></html>'
    )
