"""Optional local cache for audited scopes and replayable model responses."""

import hashlib
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any


def scoped_equipment(equipment: dict, allowed_equipment_ids: set[str] | None) -> dict:
    """Use exactly the same equipment in the inventory prompt and its cache key."""
    from .generator import ADDITIONAL_LOAD_EQUIPMENT_TYPES

    return {
        "equipments": [
            item for item in equipment.get("equipments", [])
            if allowed_equipment_ids is None or item.get("id") in allowed_equipment_ids
            or item.get("type") in ADDITIONAL_LOAD_EQUIPMENT_TYPES
        ],
        "accessoryEquipments": equipment.get("accessoryEquipments", []),
    }


def _digest(value: Any) -> str:
    data = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


class InventoryCache:
    """Cache inventory scopes and individual drafts. Callers revalidate both on read."""

    def __init__(self, directory: str | Path, namespace: Any):
        from .generator import AUDIT_SYSTEM_PROMPT, INVENTORY_CANDIDATE_SCHEMA, INVENTORY_SYSTEM_PROMPT

        self.directory = Path(directory).expanduser()
        self.version = _digest([
            1, namespace, INVENTORY_SYSTEM_PROMPT, AUDIT_SYSTEM_PROMPT, INVENTORY_CANDIDATE_SCHEMA,
        ])

    def _path(self, equipment, allowed_equipment_ids, request, audit_passes) -> Path:
        key = _digest([
            self.version, scoped_equipment(equipment, allowed_equipment_ids),
            None if allowed_equipment_ids is None else sorted(allowed_equipment_ids),
            request.strip(), audit_passes,
        ])
        return self.directory / f"{key}.json"

    def get(self, equipment, allowed_equipment_ids, request, audit_passes) -> list[dict] | None:
        path = self._path(equipment, allowed_equipment_ids, request, audit_passes)
        return self._read(path)

    def draft_path(self, messages, use_reasoner):
        key = _digest([self.version, "definition", messages, use_reasoner])
        return self.directory / "drafts" / f"{key}.json"

    def get_draft(self, path):
        rows = self._read(path)
        return rows[0] if rows and len(rows) == 1 else None

    def put_draft(self, path, definition):
        self._write(path, [definition])

    def discovery_call(self, messages, use_reasoner, fetch, *, validate):
        """Checkpoint one response. Replay still goes through the caller's physical checks."""
        from .mechanics import _unique

        def nonfinite(token):
            raise ValueError(token)

        def admissible(raw):
            if not isinstance(raw, str) or not raw.strip():
                return False
            try:
                data = json.loads(raw, object_pairs_hook=_unique, parse_constant=nonfinite)
                return isinstance(data, dict) and bool(data) and validate(raw)
            except (ValueError, RecursionError):
                return False

        key = _digest([self.version, "discovery", messages, use_reasoner])
        path = self.directory / "discovery" / f"{key}.json"
        saved = self.get_draft(path)
        if saved and admissible(saved.get("response")):
            return saved["response"]
        response = fetch()
        if admissible(response):
            self.put_draft(path, {"response": response})
        return response

    @staticmethod
    def _read(path):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            candidates = payload["candidates"]
            if (isinstance(candidates, list) and all(isinstance(row, dict) for row in candidates)
                    and payload["digest"] == _digest([path.stem, candidates])):
                return candidates
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            pass
        return None

    def put(self, equipment, allowed_equipment_ids, request, audit_passes, candidates) -> None:
        path = self._path(equipment, allowed_equipment_ids, request, audit_passes)
        self._write(path, candidates)

    @staticmethod
    def _write(path, candidates):
        payload = {"candidates": candidates, "digest": _digest([path.stem, candidates])}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=path.parent) as staging:
                temporary = Path(staging) / path.name
                temporary.write_text(json.dumps(payload, allow_nan=False), encoding="utf-8")
                temporary.replace(path)
        except OSError as error:
            logging.getLogger(__name__).warning("Could not cache exercise inventory at %s: %s", path, error)

    def review_path(self, stage, row, equipment):
        from .generator import CONTENT_AUTHORITY_VERSION, _all_equipment_items, _linked_equipment_ids
        items = _all_equipment_items(equipment)
        gear = {key: items[key] for key in _linked_equipment_ids(row)}
        key = _digest([self.version, CONTENT_AUTHORITY_VERSION, stage, row, gear])
        return self.directory / stage / f"{key}.json"

    def review_batch(self, stage, review, client, batch, equipment, caller, *, isolated=False):
        """Cache completed decisions only. Never count one reviewer as two votes."""
        from .generator import _structured_definition_errors
        namespace = stage + '-isolated' if isolated else stage
        paths = {row['id']: self.review_path(namespace, row, equipment) for row in batch}
        retained = {}
        missing = []
        for row in batch:
            saved = self.get_draft(paths[row['id']])
            if stage == 'feasibility':
                if saved == row:
                    retained[row['id']] = row
                    continue
            elif saved and set(saved) == {'muscleGroups', 'secondaryMuscleGroups'}:
                merged = dict(row, **saved)
                if not _structured_definition_errors(merged, equipment):
                    retained[row['id']] = merged
                    continue
            missing.append(row)
        discards = []
        if missing:
            result = review(client, missing, equipment, caller)
            if stage == 'feasibility':
                reviewed, discards = result
            else:
                reviewed = result
            for row in reviewed:
                retained[row['id']] = row
                data = row if stage == 'feasibility' else {
                    key: row[key] for key in ('muscleGroups', 'secondaryMuscleGroups')
                }
                self.put_draft(paths[row['id']], data)
        ordered = [retained[row['id']] for row in batch if row['id'] in retained]
        return (ordered, discards) if stage == 'feasibility' else ordered
