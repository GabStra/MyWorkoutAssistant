"""GPU admission shared by standalone waves and the staged queue service."""
from __future__ import annotations

from contextlib import contextmanager
import json
import threading
import time


class CandidateWallTimeBudgetExpired(TimeoutError):
    """A candidate deadline, rather than the VLM service, ended a request."""


class WaveGpuGate:
    """Share a wave's VLM slots; serialize extraction and prefer ready reviews."""

    def __init__(self):
        self.condition = threading.Condition()
        self.owner = None
        self.users = 0
        self.review_waiters = 0
        self._lanes = {"__global__": {"owner": None, "users": 0, "review_waiters": 0}}

    def has_shared_model_capacity(self):
        with self.condition:
            lane = self._lanes.get("llama", {})
            return lane.get("users", 0) < lane.get("slots", 0)

    @contextmanager
    def phase(self, wave_id, stage, cancelled=lambda: False, *, deadline=None, gpu_lane=None, llama_slots=None):
        if stage == "cpu_preparation":
            yield cancelled
            return
        def check_deadline():
            if deadline is not None and time.perf_counter() >= deadline:
                raise CandidateWallTimeBudgetExpired("Candidate budget expired waiting for the GPU")

        key = (wave_id, stage)
        review = stage == "final_review"
        lane_name = str(gpu_lane) if gpu_lane is not None else "__global__"
        pooled = (
            lane_name == "llama" and (review or stage == "source_and_generation")
            and llama_slots is not None and llama_slots > 0
        )
        queued_at = time.perf_counter()
        next_wait_log = queued_at + 5.0
        with self.condition:
            lane = self._lanes.setdefault(
                lane_name, {"owner": None, "users": 0, "review_waiters": 0}
            )
            # FIFO within each class. Allow at most two reviews to pass a waiting source.
            ticket = (review, object())
            waiting = lane.setdefault("waiting", [])
            waiting.append(ticket)
            if review:
                lane["review_waiters"] += 1
                if lane_name == "__global__":
                    self.review_waiters += 1
            try:
                while True:
                    global_lane = self._lanes["__global__"]
                    other_named_lanes_busy = any(
                        name != "__global__" and state["users"] > 0
                        for name, state in self._lanes.items()
                    )
                    exclusive_conflict = (
                        other_named_lanes_busy
                        if lane_name == "__global__"
                        else global_lane["users"] > 0 or global_lane["review_waiters"] > 0
                    )
                    review_waiters = (
                        sum(state["review_waiters"] for state in self._lanes.values())
                        if lane_name == "__global__"
                        else lane["review_waiters"] + global_lane["review_waiters"]
                    )
                    # Admit at the shared server limit before the session's own queue.
                    # A waiting review can then take the first slot a source releases.
                    if pooled or lane.get("slots"):
                        same_lane_conflict = bool(lane["users"]) and (
                            not pooled or lane.get("slots") != llama_slots or lane["users"] >= llama_slots
                        )
                    else:
                        same_lane_conflict = lane["owner"] is not None and not (
                            lane["owner"] == key and (review or (lane_name == "llama" and stage == "source_and_generation"))
                        )
                    if pooled:
                        prefer_review = bool(lane["review_waiters"]) and (
                            lane.get("review_streak", 0) < 2 or all(entry[0] for entry in waiting)
                        )
                        turn = ticket == next(entry for entry in waiting if entry[0] == prefer_review)
                    else:
                        turn = review or not review_waiters
                    if not same_lane_conflict and not exclusive_conflict and turn:
                        break
                    if cancelled():
                        raise KeyboardInterrupt("Motion run was cancelled waiting for the GPU")
                    check_deadline()
                    if time.perf_counter() >= next_wait_log:
                        print(json.dumps({"event": "wave_gpu_admission_wait", "waveId": wave_id,
                                          "requestedPhase": stage, "gpuLane": gpu_lane,
                                          "owner": lane["owner"],
                                          "reviewWaiters": lane["review_waiters"],
                                          "waitSeconds": round(time.perf_counter() - queued_at, 3)}), flush=True)
                        next_wait_log = time.perf_counter() + 5.0
                    timeout = 0.25 if deadline is None else min(0.25, deadline - time.perf_counter())
                    self.condition.wait(timeout=timeout)
                check_deadline()
                if cancelled():
                    raise KeyboardInterrupt("Motion run was cancelled before the next GPU phase")
                if pooled:
                    lane["review_streak"] = (
                        lane.get("review_streak", 0) + 1
                        if review and any(not entry[0] for entry in waiting) else 0
                    )
                    lane["slots"] = llama_slots
                    lane.setdefault("holders", []).append(key)
                lane["owner"] = key
                lane["users"] += 1
                if lane_name == "__global__":
                    self.owner = lane["owner"]
                    self.users = lane["users"]
            finally:
                waiting.remove(ticket)
                if review:
                    lane["review_waiters"] -= 1
                    if lane_name == "__global__":
                        self.review_waiters -= 1
                self.condition.notify_all()
        try:
            yield
        finally:
            with self.condition:
                lane["users"] -= 1
                if pooled:
                    lane["holders"].remove(key)
                    if lane["users"]:
                        lane["owner"] = lane["holders"][-1]
                    else:
                        lane.pop("slots")
                if not lane["users"]:
                    lane["owner"] = None
                if lane_name == "__global__":
                    self.users = lane["users"]
                    self.owner = lane["owner"]
                self.condition.notify_all()
