import json
import threading

import pytest

from exercise_motion_v2.discovery import equipment, llama_server
from exercise_motion_v2.discovery.model import ClientError

SCHEMA = {"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}}


@pytest.fixture
def server(monkeypatch, tmp_path):
    state = {"served": ["model-a"], "replies": [], "asked": 0}

    def chat(*args):
        state["asked"] += 1
        reply = state["replies"].pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setenv("MWA_MOTION_CACHE", str(tmp_path))
    monkeypatch.setattr(llama_server, "chat", chat)
    monkeypatch.setattr(llama_server, "_served", lambda url: state["served"])
    return state


def ask(prompt="q", image=b"frame", schema=SCHEMA):
    return llama_server.LlamaCppClient(schema, "http://x").ask(prompt, [image], 1.0)


def test_same_request_is_asked_once_and_any_change_asks_again(server):
    server["replies"] = ['{"ok": true}'] * 5
    assert ask() == ask() == '{"ok": true}' and server["asked"] == 1
    ask(prompt="other")
    ask(image=b"other")
    ask(schema={**SCHEMA, "properties": {}})
    server["served"] = ["model-b"]
    ask()
    assert server["asked"] == 5


def test_errors_and_incomplete_replies_are_not_kept(server):
    server["replies"] = [ClientError("timeout"), '{"ok": tr', "{}", '{"ok": false}']
    with pytest.raises(ClientError):
        ask()
    assert [ask(), ask(), ask(), ask()] == ['{"ok": tr', "{}", '{"ok": false}', '{"ok": false}']
    assert server["asked"] == 4


def test_unidentified_server_is_never_cached(server):
    server["served"], server["replies"] = None, ['{"ok": true}'] * 2
    ask(), ask()
    assert server["asked"] == 2


def test_equipment_looks_are_in_flight_together():
    together = threading.Barrier(equipment.LOOKS, timeout=5)
    reply = {"held": "nothing", "dumbbells": 0, "handsSeen": 2, "emptyHandsSeen": 2, "sideView": False, "frontView": False,
             "sharedWeight": False, "benchUsed": False, "rackSeen": False}

    class Client:
        def ask(self, prompt, images, timeout):
            together.wait()
            return json.dumps(reply)

    assert equipment.observe(Client(), [b"a", b"b", b"c", b"d", b"e"]) == reply
