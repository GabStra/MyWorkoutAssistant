"""Replay past strength sessions rest by rest and record what the watch would have said.

Prototype of rule-based in-workout messages. Code picks the moment and words the message, using
only what was known then: earlier sessions, plus the sets already done today.

    python scripts/replay_workout_insights.py BACKUP.json

Open the report.html it writes to rate each message.
"""
from __future__ import annotations

import argparse
import html
import json
import statistics
from datetime import date, datetime
from pathlib import Path

WORK_TYPES = {"WeightSetData", "BodyWeightSetData"}
NOT_WORK = {"WarmupSet", "CalibrationPendingSet", "CalibrationSet"}
SHOWN_SESSIONS = 4
PROGRESSIVE_MODES = {"DOUBLE_PROGRESSION", "AUTO_REGULATION"}
LOAD_OFF_PLAN = 0.10
MIN_LOAD_OFF_KG = 1.0  # A single small plate or dumbbell step is not worth a message.
LOAD_OFF_LAST_TIME = 0.20
SHORT_REST = 0.60


def load_profile(path, profile_id=None):
    """Return (profile backup, workouts, definitions) from a full or single-profile backup."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    shared = {}
    if data.get("format") == "myworkoutassistant.fullBackup":
        shared = data.get("sharedStore") or {}
        wanted = profile_id or data.get("activeProfileId")
        profiles = {p["profileId"]: p["backup"] for p in data["profiles"]}
        if wanted not in profiles:
            raise SystemExit(f"Profile {wanted!r} is not in the backup. Available: {', '.join(profiles)}")
        data = profiles[wanted]
    own = data.get("WorkoutStore") or {}

    def merged(key):
        return {item["id"]: item for item in [*shared.get(key, []), *own.get(key, [])]}

    return data, merged("workouts"), merged("exerciseDefinitions")


def number(value):
    return f"{value:g}" if isinstance(value, float) else str(value)


def plain(value):
    return value.get("data") if isinstance(value, dict) else value


def in_session_order(records):
    """Order one session's records. Older ones lack executionSequence and `order` restarts per
    exercise, so start time leads whenever every record has one."""
    if all(r.get("startTime") for r in records):
        return sorted(records, key=lambda r: (r["startTime"], plain(r.get("executionSequence")) or 0))
    return sorted(records, key=lambda r: (plain(r.get("executionSequence")) or 0, plain(r.get("order")) or 0))


def is_work_set(record):
    data = record.get("setData") or {}
    return (data.get("type") in WORK_TYPES and not record.get("skipped")
            and data.get("subCategory") not in NOT_WORK)


def load_of(data):
    return data.get("actualWeight", data.get("additionalWeight", 0))


def describe(data):
    added = "" if data["type"] == "WeightSetData" else " added"
    rir = data.get("autoRegulationRIR", data.get("calibrationRIR"))
    effort = "" if rir is None else f", {number(rir)} reps in reserve"
    return f"{number(load_of(data))} kg{added} x {data.get('actualReps')}{effort}"


def compact(sets):
    """"62 kg x 8, 8, 8; 61 kg x 9": consecutive sets at one load share it."""
    groups = []
    for data in sets:
        label = f"{number(load_of(data))} kg" + ("" if data["type"] == "WeightSetData" else " added")
        rir = data.get("autoRegulationRIR", data.get("calibrationRIR"))
        reps = f"{data.get('actualReps')}" + ("" if rir is None else f" ({number(rir)} in reserve)")
        if groups and groups[-1][0] == label:
            groups[-1][1].append(reps)
        else:
            groups.append((label, [reps]))
    return "; ".join(f"{label} x {', '.join(reps)}" for label, reps in groups)


def session_key(history):
    return history.get("date", ""), history.get("startTime") or history.get("time", "")


def template_plan(history, workout, exercise):
    """(work sets, rest seconds) as written in the workout, only when that was knowable then.

    Progression rewrites templates, imported history had its template built from the results, and
    a workout created later says nothing about that day. Each of those would leak the answer.
    """
    if (not exercise or exercise.get("progressionMode") != "OFF" or history.get("origin") == "USER_IMPORTED"
            or not workout.get("creationDate") or workout["creationDate"] > history["date"]):
        return [], None
    sets = [s for s in exercise.get("sets", []) if s.get("subCategory", "WorkSet") == "WorkSet"]
    planned = [(s.get("weight", s.get("additionalWeight")), s["reps"]) for s in sets if s.get("reps") is not None]
    rests = {s.get("timeInSeconds") for s in sets if s.get("type") == "RestSet"}
    return planned, rests.pop() if len(rests) == 1 else None


class Replay:
    def __init__(self, backup, workouts, definitions):
        self.backup = backup
        self.workouts = workouts
        self.histories = sorted((h for h in backup["WorkoutHistories"] if h.get("isDone")), key=session_key)
        grouped = {}
        for record in [*backup["SetHistories"], *(backup.get("RestHistories") or [])]:
            grouped.setdefault(record.get("workoutHistoryId"), []).append(record)
        self.sets = {key: in_session_order(records) for key, records in grouped.items()}
        self.position = {r["id"]: index for records in self.sets.values() for index, r in enumerate(records)}
        self.progressions = {(p.get("workoutHistoryId"), p.get("exerciseId")): p
                             for p in backup.get("ExerciseSessionProgressions", [])}
        self.template_names = {}
        for workout in workouts.values():
            for exercise in exercises_of(workout):
                self.template_names[exercise["id"]] = exercise.get("name")
        self.definitions = definitions

    def name(self, record):
        definition = self.definitions.get(record.get("exerciseDefinitionIdSnapshot")) or {}
        return (record.get("exerciseNameSnapshot") or self.template_names.get(record.get("exerciseId"))
                or definition.get("name") or "Unknown exercise")

    def work_sets(self, history, name):
        return [r for r in self.sets.get(history["id"], []) if is_work_set(r) and self.name(r) == name]

    def earlier(self, history, name):
        """Sessions of this exercise before [history], newest first."""
        found = []
        for other in reversed(self.histories):
            if session_key(other) < session_key(history):
                records = self.work_sets(other, name)
                if records:
                    found.append((other, records))
        return found

    def history_text(self, history, name, sessions=5, skip=0):
        today = date.fromisoformat(history["date"])
        earlier = self.earlier(history, name)[skip:skip + max(1, min(sessions, 12))]
        rows = [f"{(today - date.fromisoformat(other['date'])).days} days ago: "
                + compact([r["setData"] for r in records]) for other, records in earlier]
        return "\n".join(rows) or "No older sessions of this exercise."

    def strength_sessions(self, count):
        chosen = [h for h in self.histories if sum(map(is_work_set, self.sets.get(h["id"], []))) >= 4]
        return chosen[-count:]

    def rest_before(self, history, record):
        """Seconds of the recorded rest immediately before [record], if any."""
        workout = self.workouts.get(history.get("workoutId")) or {}
        side_rest = next((e.get("intraSetRestInSeconds") for e in exercises_of(workout)
                          if e["id"] == record.get("exerciseId")), None)
        before = self.sets[history["id"]][:self.position[record["id"]]]
        # Unilateral sets record the pause between sides as a rest too; the app's export skips it.
        while before and side_rest and (before[-1].get("setData") or {}).get("startTimer") == side_rest:
            before.pop()
        if not before:
            return None
        rest = before[-1]
        if (rest.get("setData") or {}).get("type") != "RestSetData" or not (rest.get("startTime") and rest.get("endTime")):
            return None
        seconds = (datetime.fromisoformat(rest["endTime"]) - datetime.fromisoformat(rest["startTime"])).total_seconds()
        return int(seconds) if seconds > 0 else None

    def done_sets(self, history, record):
        """Work sets of [record]'s exercise completed up to and including it."""
        so_far = self.sets[history["id"]][:self.position[record["id"]] + 1]
        return [r for r in so_far if is_work_set(r) and self.name(r) == self.name(record)]

    def plan(self, history, record):
        """(planned (load, reps), rep range, planned rest, progression state), as known that day."""
        workout = self.workouts.get(history.get("workoutId")) or {}
        exercise = next((e for e in exercises_of(workout) if e["id"] == record.get("exerciseId")), None)
        progression = self.progressions.get((history["id"], record.get("exerciseId"))) or {}
        planned = [(s["weight"], s["reps"]) for s in progression.get("expectedSets") or []]
        data = record["setData"]
        if data["type"] == "BodyWeightSetData":
            # Progression records total load for bodyweight work; templates already hold added load.
            body = data.get("relativeBodyWeightInKg") or 0
            planned = [(round(w - body, 2), reps) for w, reps in planned]
        written, rest_target = template_plan(history, workout, exercise)
        rep_range = None
        if (exercise or {}).get("progressionMode") in PROGRESSIVE_MODES:
            if exercise.get("minReps") and exercise.get("maxReps"):
                rep_range = exercise["minReps"], exercise["maxReps"]
        return planned or written, rep_range, rest_target, progression.get("progressionState")

    def sets_left(self, history, record):
        """Planned work sets still to do; None when no plan is known."""
        planned = self.plan(history, record)[0]
        return max(0, len(planned) - len(self.done_sets(history, record))) if planned else None

    def usual_rest(self, history, record):
        """Planned rest, else the median rest between sets of this exercise in recent sessions."""
        planned = self.plan(history, record)[2]
        if planned:
            return planned
        rests = [rest for other, records in self.earlier(history, self.name(record))[:SHOWN_SESSIONS]
                 for later in records[1:] if (rest := self.rest_before(other, later))]
        return statistics.median(rests) if rests else None

    def findings(self, history, record):
        """{rule: message} for every rule this set breaks."""
        index = len(self.done_sets(history, record)) - 1
        planned, rep_range, _, _ = self.plan(history, record)
        target = planned[index] if index < len(planned) else None
        data = record["setData"]
        reps, load = data.get("actualReps") or 0, load_of(data)
        found = {}
        if rep_range and reps < rep_range[0]:
            found["reps"] = f"{reps} reps, under your {rep_range[0]}-{rep_range[1]} range. Go lighter or rest longer."
        elif not rep_range and target and reps < target[1]:
            found["reps"] = f"{reps} reps, short of the planned {target[1]}. Go lighter or rest longer."
        if target and target[0] and abs(load - target[0]) >= max(MIN_LOAD_OFF_KG, LOAD_OFF_PLAN * target[0]):
            found["load"] = f"You used {number(load)} kg; today's plan says {number(target[0])} kg."
        elif not planned:
            earlier = self.earlier(history, self.name(record))
            if earlier and index < len(earlier[0][1]):
                then = load_of(earlier[0][1][index]["setData"])
                if then and abs(load - then) >= max(MIN_LOAD_OFF_KG, LOAD_OFF_LAST_TIME * then):
                    found["load"] = f"You used {number(load)} kg; last time this set was {number(then)} kg."
        rest, usual = self.rest_before(history, record), self.usual_rest(history, record)
        if index and rest and usual and rest < SHORT_REST * usual:
            found["rest"] = f"You rested {rest} s; you usually take {number(usual)} s."
        return found

    def message(self, history, record):
        """What to say in the rest after [record]; empty means stay quiet."""
        if self.sets_left(history, record) == 0:
            return ""
        *before, _ = self.done_sets(history, record)
        said = {rule for earlier in before for rule in self.findings(history, earlier)}
        return " ".join(text for rule, text in self.findings(history, record).items() if rule not in said)

    def brief(self, history, record):
        """Facts known right after [record] was completed."""
        name = self.name(record)
        current = self.done_sets(history, record)
        planned, rep_range, rest_target, state = self.plan(history, record)
        data = record["setData"]
        lines = [f"{name}: {len(current)} work sets done" + (f" of {len(planned)} planned" if planned else "")]
        notes = [f"rep range {rep_range[0]}-{rep_range[1]}"] if rep_range else []
        notes += [{"PROGRESS": "asks for more than before", "RETRY": "repeats a target missed before",
                   "DELOAD": "deliberately lighter deload"}[state]] if state in ("PROGRESS", "RETRY", "DELOAD") else []
        if planned:
            plan_sets = [{"type": data["type"], "actualWeight": w or 0, "additionalWeight": w or 0,
                          "actualReps": reps} for w, reps in planned]
            lines.append(f"Plan: {compact(plan_sets)}" + (f" ({'; '.join(notes)})" if notes else ""))
        else:
            lines.append("Plan: not recorded" + (f" ({'; '.join(notes)})" if notes else ""))
        lines.append("Today: " + compact([r["setData"] for r in current]))
        rest = self.rest_before(history, current[-1])
        if rest:
            lines.append(f"Rest before the last set: {rest} s" + (f" (planned {rest_target} s)" if rest_target else ""))
        elif rest_target:
            lines.append(f"Planned rest: {rest_target} s")

        earlier = self.earlier(history, name)
        findings = []
        target = planned[len(current) - 1] if len(current) <= len(planned) else None
        verdict = set_check(data, target, rep_range)
        if verdict:
            findings.append(verdict)
        if earlier and len(current) <= len(earlier[0][1]):
            then = earlier[0][1][len(current) - 1]["setData"]
            findings.append(f"versus the same set last time: load {load_of(data) - load_of(then):+g} kg, "
                            f"reps {(data.get('actualReps') or 0) - (then.get('actualReps') or 0):+d}")
        if rep_range and (data.get("actualReps") or 0) < rep_range[0]:
            recent = earlier[:3]
            short = sum(any((r["setData"].get("actualReps") or 0) < rep_range[0] for r in records)
                        for _, records in recent)
            if recent:
                findings.append(f"{short} of the last {len(recent)} sessions also had a set under {rep_range[0]} reps")
        if findings:
            lines.append(f"Set {len(current)}: " + "; ".join(findings) + ".")

        if earlier:
            lines.append("History:\n" + self.history_text(history, name, SHOWN_SESSIONS))
        else:
            lines.append("First recorded session of this exercise.")
        return "\n".join(lines)

    def moments(self, history):
        """Every rest that follows a work set, except after the session's final set."""
        records = [r for r in self.sets.get(history["id"], []) if is_work_set(r)]
        return records[:-1]


def exercises_of(workout):
    for component in workout.get("workoutComponents") or []:
        if component.get("type") == "Exercise":
            yield component
        elif component.get("type") == "Superset":
            yield from component.get("exercises") or []


def set_check(data, target, rep_range):
    """What the last set means against the range and that set's plan; the model must not work this out."""
    reps = data.get("actualReps") or 0
    findings = []
    if rep_range:
        low, high = rep_range
        where = "below" if reps < low else "above" if reps > high else "inside"
        findings.append(f"{reps} reps is {where} the {low}-{high} rep range")
    if target:
        weight, planned_reps = target
        if not rep_range:
            difference = reps - planned_reps
            findings.append(f"reps met the planned {planned_reps}" if not difference else
                            f"{abs(difference)} reps {'over' if difference > 0 else 'short of'} the planned {planned_reps}")
        change = round(load_of(data) - (weight or 0), 2)
        findings.append("load as planned" if not change else
                        f"load {number(abs(change))} kg {'above' if change > 0 else 'below'} the plan")
    return "; ".join(findings)


def report(rows):
    cards = []
    for index, row in enumerate(rows):
        action = "message" if row["message"] else "silent"
        rating = "".join(f'<label><input type="radio" name="r{index}" value="{v}"> {v}</label> '
                         for v in ("useful", "obvious", "wrong", "missed"))
        cards.append(
            f'<section class="{action}" data-id="{html.escape(row["id"])}">'
            f"<h3>{html.escape(row['title'])}</h3>"
            f"<p class=msg>{html.escape(row['message'] or action)}</p>"
            f"<details><summary>What was known</summary><pre>{html.escape(row['brief'])}</pre></details>"
            f"<p>{rating}</p></section>")
    spoken = sum(bool(row["message"]) for row in rows)
    return f"""<!doctype html><meta charset="utf-8"><title>Workout insight replay</title>
<style>body{{font:16px system-ui;max-width:760px;margin:auto;padding:16px}}
section{{border:1px solid #ccc;border-radius:8px;padding:8px 16px;margin:12px 0}}
.silent{{opacity:.6}}.message .msg{{font-weight:600}}pre{{white-space:pre-wrap}}</style>
<h1>{spoken} messages in {len(rows)} rests</h1>
<p>Rate the messages. On a silent rest, pick "missed" if something should have been said.</p>
<button onclick="save()">Download ratings</button>
{"".join(cards)}
<script>
function save() {{
  const out = [...document.querySelectorAll('section')].map(s => ({{id: s.dataset.id,
    rating: s.querySelector('input:checked')?.value}})).filter(r => r.rating);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], {{type: 'application/json'}}));
  a.download = 'ratings.json';
  a.click();
}}
</script>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("backup", type=Path)
    parser.add_argument("--profile", help="profile id in a full backup; default is the active one")
    parser.add_argument("--sessions", type=int, default=10, help="latest strength sessions to replay")
    parser.add_argument("--out", type=Path, default=Path("build/insight_replay"))
    args = parser.parse_args(argv)

    replay = Replay(*load_profile(args.backup, args.profile))
    moments = [(h, r) for h in replay.strength_sessions(args.sessions) for r in replay.moments(h)]

    args.out.mkdir(parents=True, exist_ok=True)
    rows = [{"id": record["id"], "message": replay.message(history, record), "brief": replay.brief(history, record),
             "title": f"{history['date']} · {replay.name(record)} · {describe(record['setData'])}"}
            for history, record in moments]
    (args.out / "results.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    (args.out / "report.html").write_text(report(rows), encoding="utf-8")
    print(f"{sum(bool(r['message']) for r in rows)} messages in {len(rows)} rests written to {args.out / 'report.html'}")


if __name__ == "__main__":
    main()
