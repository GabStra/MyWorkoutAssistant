import json
import sys

import pytest

from workout_generator_pkg import interactive_shell as shell, prescribed_plan


@pytest.fixture
def library(tmp_path):
    source = {
        "equipments": [{"id": "p", "type": "CABLE", "capabilities": ["HIGH", "HANDLE"]}],
        "accessoryEquipments": [{"id": "s", "type": "ACCESSORY"}],
        "exerciseDefinitions": [
            {"id": "free", "name": "Free"},
            {"id": "loaded", "name": "Loaded", "equipmentId": "p"},
            {"id": "supported", "name": "Supported", "requiredAccessoryEquipmentIds": ["s"]},
        ],
    }
    path = tmp_path / "source.json"
    path.write_text(json.dumps(source))
    return path


def test_explicit_equipment_reaches_planner_without_restoring_old_gear(library, tmp_path, monkeypatch):
    current = {"equipments": [{"id": "p", "name": "Renamed", "type": "CABLE",
                               "capabilities": ["HANDLE", "HIGH"]}]}
    path = tmp_path / "gear.json"
    path.write_text(json.dumps(current))
    monkeypatch.setattr(sys, "argv", ["generator", "--equipment-file", str(path),
                                     "--exercise-library-file", str(library),
                                     "--prescribed-plan-file", "plan.txt"])
    monkeypatch.setattr(prescribed_plan, "run_prescribed_plan", lambda _, gear, *a, **k: gear)
    loaded = shell.main(prescribed_options={})
    assert loaded["equipments"] == current["equipments"]
    assert loaded["accessoryEquipments"] == []
    assert [row["id"] for row in loaded["exerciseDefinitions"]] == ["free", "loaded"]


@pytest.mark.parametrize("items", [[], [{"id": "p", "type": "CABLE", "capabilities": ["HIGH"]}],
                                   [{"id": "p", "type": "OTHER", "capabilities": ["HIGH", "HANDLE"]}]])
def test_explicit_inventory_filters_legacy_rows_even_when_empty(library, items):
    payload = shell._load_exercise_library_payload(library, {"equipments": items})
    assert [row["id"] for row in payload["exerciseDefinitions"]] == ["free"]


def test_no_compatible_rows_does_not_fall_back_to_unrestricted_generation(library):
    source = json.loads(library.read_text())
    source["exerciseDefinitions"].pop(0)
    library.write_text(json.dumps(source))
    with pytest.raises(ValueError, match="No exercises remain"):
        shell._load_exercise_library_payload(library, {"equipments": []})


def test_reviewed_row_only_requires_its_bound_capabilities(library):
    from workout_generator_pkg.library_profiles import FIELDS, VERSION, binding, review_revision

    source = json.loads(library.read_text())
    row = source["exerciseDefinitions"][1]
    profile = row["planningProfile"] = {
        "version": VERSION, "binding": binding(row, {"p": source["equipments"][0]}),
        "inferred": {"setupCue": "Stand upright."}, "review": "independent_pass",
        "unresolved": sorted(FIELDS - {"setupCue"}), "requiredCapabilities": {"p": ["HIGH"]},
    }
    profile["revision"] = review_revision(profile)
    library.write_text(json.dumps(source))
    for cap, expected in [("HIGH", ["free", "loaded"]), ("HANDLE", ["free"])]:
        gear = {"equipments": [{"id": "p", "type": "CABLE", "name": "Renamed", "capabilities": [cap]}]}
        loaded = shell._load_exercise_library_payload(library, gear)
        assert [r["id"] for r in loaded["exerciseDefinitions"]] == expected
