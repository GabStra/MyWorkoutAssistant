"""Reproduce the audited release from its unchanged source. Run with the repo Python."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload


def curate():
    raw = (HERE.parent / "updated.json").read_bytes()
    review = (HERE / "audit.json").read_bytes()
    audit = json.loads(review)
    if (sha256(review).hexdigest() != "4e55fc761503a5ad016d103b9e78b7818a25b2cc65b7f04560216f82b965b5d7"
            or sha256(raw).hexdigest() != audit["sha256"]):
        raise ValueError("This release requires the original reviewed snapshot and matching audit.")
    library = json.loads(raw)
    rows = dict(enumerate(library["exerciseDefinitions"], 1))
    if library["exerciseMovements"] or len({r["id"] for r in rows.values()}) != 569:
        raise ValueError("Unexpected movement links or exercise IDs.")

    holds = {}
    for entry, (n, row) in zip(audit["entries"], rows.items(), strict=True):
        if (entry["n"], entry["id"], entry["name"]) != (n, row["id"], row["name"]):
            raise ValueError(f"Audit identity mismatch at {n}")
        if entry["status"] == "Hold":
            holds[n] = dict(n=n, definition=row, findings=entry["findings"])

    # These are decisions for this specific snapshot, not general naming rules.
    retain = {55: 53, 557: 284, 462: 355, 559: 532, 452: 146, 448: 381}
    archived, aliases, proposed, overlaps = {}, [], [], []
    for group in audit["groups"]:
        if group["type"] == "Overlap":
            overlaps.append(group)
            continue
        target, source = group["indices"]
        if retain.get(source) != target or target in holds:
            raise ValueError(f"Unreviewed comparison {group['indices']}")
        mapping = dict(sourceId=rows[source]["id"], retainedId=rows[target]["id"], **group)
        if source in holds:
            proposed.append(mapping)
        else:
            aliases.append(mapping)
            archived[source] = dict(n=source, definition=rows[source])

    active = [r for n, r in rows.items() if n not in holds and n not in archived]
    if (len(active), len(holds), len(archived), len(proposed), len(overlaps)) != (540, 26, 3, 3, 22):
        raise ValueError("Unexpected release counts.")
    origin = dict(source="../updated.json", sha256=audit["sha256"])
    return {
        "active.json": {**library, "exerciseDefinitions": active},
        "quarantine.json": dict(**origin, records=list(holds.values())),
        "resolution.json": dict(
            **origin, aliases=aliases, proposedAliases=proposed, archived=list(archived.values()),
            overlaps=overlaps,
            policy="Aliases apply to selection only. Keep original history, loads and tracking modes. "
                   "Proposed aliases remain quarantined. No merges based on overlap alone.",
        ),
    }


def publish():
    outputs = curate()
    with TemporaryDirectory(dir=HERE) as tmp:
        stage = Path(tmp)
        for name, payload in outputs.items():
            (stage / name).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        active = json.loads((stage / "active.json").read_bytes())
        loaded = _load_exercise_library_payload(str(stage / "active.json"))
        for key in ("exerciseDefinitions", "equipments", "accessoryEquipments"):
            if [r["id"] for r in loaded[key]] != [r["id"] for r in active[key]]:
                raise ValueError(f"Production load changed {key} IDs.")
        quarantine = json.loads((stage / "quarantine.json").read_bytes())
        resolution = json.loads((stage / "resolution.json").read_bytes())
        removed = quarantine["records"] + resolution["archived"]
        for entry in sorted(removed, key=lambda x: x["n"]):
            active["exerciseDefinitions"].insert(entry["n"] - 1, entry["definition"])
        if active != json.loads((HERE.parent / "updated.json").read_bytes()):
            raise ValueError("Cannot reconstruct all 569 original records from the release.")
        for name in outputs:
            (stage / name).replace(HERE / name)
    print("Verified 540 active, 26 quarantined and 3 archived. All 569 records recoverable.")


if __name__ == "__main__":
    publish()
