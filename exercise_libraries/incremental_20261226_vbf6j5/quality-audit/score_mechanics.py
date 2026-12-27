"""Score a completed generic mechanics run by ID, without feeding audit labels into inference."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
PRIOR = ("Hold", "Check", "Specialist", "Unflagged")
OUTCOMES = ("REJECT", "REVIEW", "PASS")


def index(rows):
    if not isinstance(rows, list):
        raise ValueError("Expected an array of exercise records")
    result = {}
    for row in rows:
        key = row["id"]
        if not isinstance(key, str) or not key or key in result:
            raise ValueError(f"Invalid or duplicate exercise ID {key!r}")
        result[key] = row
    return result


def compare(folder):
    source = (folder.parent / "updated.json").read_bytes()
    audit = json.loads((folder / "audit.json").read_bytes())
    if sha256(source).hexdigest() != audit["sha256"]:
        raise ValueError("Source library differs from the audited snapshot")
    source_rows = index(json.loads(source)["exerciseDefinitions"])
    baseline = index(audit["entries"])
    scores = index(json.loads((folder / "mechanics-results.json").read_bytes()))
    if len(source_rows) != 569 or not (source_rows.keys() == baseline.keys() == scores.keys()):
        raise ValueError("Expected exactly the same 569 unique IDs in all three files")
    comparisons = []
    for n, (key, row) in enumerate(source_rows.items(), 1):
        old, new = baseline[key], scores[key]
        if (old["n"], old["name"]) != (n, row["name"]) or old["status"] not in PRIOR:
            raise ValueError(f"Invalid audit entry for {key}")
        reasons = new["reasons"]
        if (new["status"] not in OUTCOMES or not isinstance(new["profile"], dict)
                or not isinstance(reasons, list) or not all(isinstance(s, str) and s.strip() for s in reasons)
                or (new["status"] != "PASS" and not reasons)):
            raise ValueError(f"Invalid mechanics verdict for {key}")
        comparisons.append((old, new))
    if sum(old["status"] == "Hold" for old, _ in comparisons) != 26:
        raise ValueError("Expected 26 holds in the original audit")
    return comparisons


def fraction(n, total):
    return f"{n}/{total} ({n / total:.1%})" if total else "—"


def cell(text):
    return " ".join(text.split()).replace("|", r"\|")


def report(comparisons):
    held = [(old, new) for old, new in comparisons if old["status"] == "Hold"]
    other = [(old, new) for old, new in comparisons if old["status"] != "Hold"]
    counts = Counter(new["status"] for _, new in held)
    outside = Counter(new["status"] for _, new in other)
    caught = len(held) - counts["PASS"]
    extra = len(other) - outside["PASS"]
    repeated = [(old, new) for old, new in comparisons if new.get('repeatedReasons')]
    hits = sum(old['status'] == 'Hold' for old, _ in repeated)
    extras = len(repeated) - hits
    lines = [
        "# Phase 1 mechanics benchmark", "",
        f"**{fraction(caught, len(held))} prior holds flagged** across {len(comparisons)} exercises. "
        f"The engine rejected {counts['REJECT']}, requested review for {counts['REVIEW']} "
        f"and passed {counts['PASS']} of the holds.", "",
        f"Of the other {len(other)} exercises, {outside['REJECT']} were rejected "
        f"and {outside['REVIEW']} were sent to review. Counting both gives a potential "
        f"false-positive rate of **{fraction(extra, len(other))}**. Counting only rejections "
        f"gives **{fraction(outside['REJECT'], len(other))}**.", "",
        "## Rechecking initial flags", "",
        f"Requiring the same reason on a second pass flags **{fraction(hits, len(held))} holds** "
        f"and **{fraction(extras, len(other))} other entries**. A dagger (†) marks a repeated concern below.", "",
        "The first pass used DeepSeek V4.1 Flash with groups of up to 15. The second pass used the same "
        "model with a clarified prompt and groups of up to five shuffled by ID. It saw no previous answers. "
        "Only first-pass flags were rechecked. This was an exploratory change after inspecting initial errors. "
        "The model received labels, accessory names and available cues. The rules received structured profiles "
        "and equipment facts only. No prior verdicts were included. The benchmark is retrospective.", "",
        "These are comparisons with the [prior audit](audit.html), not confirmed error rates. "
        "Some non-holds already had open questions. A flag counts as a detection even if the "
        "reason differs from the original concern. The tables below show both reasons for each hold. "
        "Review indicates uncertainty, not a finding of physical impossibility.", "",
        "## Outcomes by original assessment", "",
        "| Prior assessment | Total | Rejected | Review | Passed | Flagged |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for label in (*PRIOR, "All"):
        tally = Counter(new["status"] for old, new in comparisons if label in ("All", old["status"]))
        total = sum(tally.values())
        lines.append(f"| {label} | {total} | {tally['REJECT']} | {tally['REVIEW']} | "
                     f"{tally['PASS']} | {fraction(total - tally['PASS'], total)} |")
    lines += ["", "## Original holds, including misses", "",
              "| # | Exercise | Original concern | Verdict | Engine reason |",
              "|---:|---|---|---|---|"]
    for old, new in held:
        issue = " ".join(f["reason"] for f in old["findings"] if f["level"] == "Hold")
        reason = ("† " if new.get("repeatedReasons") else "") + (" ".join(new["reasons"]) or "—")
        lines.append(f"| {old['n']} | {cell(old['name'])} | {cell(issue)} | "
                     f"{new['status']} | {cell(reason)} |")
    for status in ("REJECT", "REVIEW"):
        lines += ["", f"## Other exercises marked {status} ({outside[status]})", ""]
        if not outside[status]:
            lines.append("None.")
            continue
        lines += ["| # | Exercise | Prior assessment | Engine reason |", "|---:|---|---|---|"]
        for old, new in other:
            if new["status"] == status:
                lines.append(f"| {old['n']} | {cell(old['name'])} | {old['status']} | "
                             f"{'† ' if new.get('repeatedReasons') else ''}{cell(' '.join(new['reasons']))} |")
    lines += ["", "The [machine-readable results](mechanics-results.json) contain the profiles "
              "and verdicts. Row numbers follow the [original library](../updated.json). "
              "The scorer verifies the source hash and matches every ID exactly once before scoring."]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    text = report(compare(HERE))
    (HERE / "mechanics-results.md").write_text(text, encoding="utf-8")
    print("\n".join(text.splitlines()[:5]))
