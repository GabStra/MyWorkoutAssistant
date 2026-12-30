"""Which card the vision model runs on: the first whenever it can.

Where it fits, the first (faster) card holds it while the model is asked and is freed for the card stages; a second
server on the other card stays up in a batch and answers while the first is stopped. Requests choose between them in
``discovery.llama_server``; card stages choose their card in ``resources``. No running server is ever stopped.
"""
from __future__ import annotations

import contextlib
import os
import sys
import time

from .. import resources
from ..discovery.llama_server import PEER_ENV, drained, healthy, movable, peer_url, serving, spare_url
from ..discovery.model import ClientError


def first_card_server(a) -> tuple[bool, str]:
    """Whether this run places its own model server on the first card, and the server already running that it
    then only borrows. Says which server is used and why. ``a.llama_url`` becomes the one to ask first."""
    if a.accept_no_visual_review:
        return False, ""
    running = a.llama_url if healthy(a.llama_url) else ""
    free = resources.free_mib(0)
    why = ""
    if os.environ.get("MWA_LLAMA_PHASED") == "0":
        why = "MWA_LLAMA_PHASED=0"
    elif not ({0, 1} <= set(resources.visible_cards()) and movable(a.llama_url)):
        why = "a server can be placed only for a local url on a machine with two cards"
    elif (free or 0) < resources.LLAMA_MIB:
        why = f"card 0 has {free} MiB free of the {resources.LLAMA_MIB} the model needs"
    elif running and not (url := spare_url(a.llama_url)):
        why = "no free port"
    if why:
        print(f"vision model: {f'the running server at {running}' if running else 'two-card placement'} ({why})",
              flush=True)
        return False, ""
    if running:
        a.llama_url = url
    print(f"vision model: own server on card 0 at {a.llama_url} (it fits, {free} MiB free)"
          + (f"; {running} is left running" if running else ""), flush=True)
    return True, running


@contextlib.contextmanager
def model_server(a):
    """The server alone on the first card; where it does not fit there, its usual two-card placement."""
    if not healthy(a.llama_url):  # a running server is reused wherever it is: no memory to wait for
        resources.make_room("llama", 0, resources.LLAMA_MIB)
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(serving(a.llama_url, card=0))
        except ClientError as exc:
            print(f"{exc}; using the other server or the two-card placement", file=sys.stderr)
            stack.enter_context(serving(a.llama_url))
        try:
            yield
        finally:
            with drained(a.llama_url):  # reviews in flight finish before the server goes
                stack.close()
            deadline = time.monotonic() + 15.0
            while healthy(a.llama_url) and time.monotonic() < deadline:
                time.sleep(0.5)


@contextlib.contextmanager
def peer_server(a, running: str = ""):
    """A second server whole on the second card: the ``running`` one, else one started where it fits beside
    detection. Yields whether one serves; inside an outer one, that one."""
    from ..discovery.llama_server import _is_basalt_url
    if _is_basalt_url(a.llama_url):  # basalt-serve overlap already spans both cards; no second peer llama-server
        yield False
        return
    if os.environ.get(PEER_ENV):
        yield True
        return
    url = running if running and healthy(running) else peer_url(a.llama_url)
    with contextlib.ExitStack() as stack:
        serves = url == running or (
            (resources.free_mib(1) or 0) >= resources.LLAMA_MIB + resources.DETECT_MIB and not healthy(url))
        if serves:
            try:
                # a running one is only held, so that its owner waits for this run before stopping it
                stack.enter_context(serving(url, card=1))
                os.environ[PEER_ENV] = url
                stack.callback(os.environ.pop, PEER_ENV, None)
            except ClientError as exc:
                print(f"{exc}; continuing with one server", file=sys.stderr)
                serves = False
        yield serves


def beside_model() -> tuple[int, ...]:
    """Pin YOLO + pure-fp16 ViTPose-H to GPU 0 (4070 Super) so workers share one warm fast container
    instead of spilling onto P40 (fp32, CUDNN_STATUS_NOT_SUPPORTED, contends with basalt experts)."""
    return (0,) if 0 in resources.visible_cards() else (1,)
