"""Package transitions and final artifact admission."""
from __future__ import annotations

from typing import Any

from exercise_motion_pkg.contracts.bounded_lineage import (
    BOUNDED_MOVEMENT_REBAKE,
    BOUNDED_MOVEMENT_SELECTION,
    _has_complete_bounded_lineage,
    _has_valid_payload_identity,
    _is_valid_selection_interval,
    _selection_id,
)
from exercise_motion_pkg.contracts.artifact_lineage import (
    FULL_CLIP_BAKE,
    CYCLE_SELECTION,
    CYCLIC_REBAKE,
    PACKAGED_MOVEMENT,
    MANUAL_REVIEW_PACKAGE,
    TERMINAL_ARTIFACT_CLASSES,
    PACKAGED_ARTIFACT_CLASSES,
    ARTIFACT_HISTORY_START_CLASSES,
    ALLOWED_ARTIFACT_TRANSITIONS,
    validate_artifact_history,
    expected_artifact_terminal,
    validate_artifact_state,
    classify_baked_artifact,
    build_artifact_state,
    baked_payload_identity,
    cycle_selection_evidence,
    bounded_movement_selection_evidence,
    _source_interval_for_selected_parent,
    _has_complete_cycle_lineage,
    _has_complete_full_clip_lineage,
    _selection_interval,
    _selection_interval_matches_payload,
)


def validate_packaged_artifact_state(
    state: Any,
    *,
    movement_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a terminal package state and its allowed transition from a movement."""
    if not isinstance(state, dict):
        raise ValueError("Packaged artifact state must be an object")
    if type(state.get("schemaVersion")) is not int or state["schemaVersion"] != 1:
        raise ValueError("Unsupported packaged artifact state schema version")
    artifact_class = state.get("artifactClass")
    if not isinstance(artifact_class, str):
        raise ValueError("Packaged artifact class must be a string")
    if artifact_class not in PACKAGED_ARTIFACT_CLASSES:
        raise ValueError(f"Unknown packaged artifact class: {artifact_class}")
    expected_approval = artifact_class == PACKAGED_MOVEMENT
    if (
        type(state.get("approvedMovement")) is not bool
        or state["approvedMovement"] != expected_approval
    ):
        raise ValueError("Packaged artifact approval flag does not match its class")
    if type(state.get("terminal")) is not bool or state["terminal"] is not True:
        raise ValueError("Packaged artifact state must be terminal")
    parent_class = state.get("parentArtifactClass")
    if not isinstance(parent_class, str):
        raise ValueError("Packaged movement parent class must be a string")
    if parent_class not in TERMINAL_ARTIFACT_CLASSES:
        raise ValueError(f"Unknown packaged movement parent class: {parent_class}")
    history = state.get("history")
    validate_artifact_history(history)
    if len(history) < 2 or history[-2] != parent_class or history[-1] != artifact_class:
        raise ValueError("Packaged artifact history does not match its parent and package class")
    if movement_state is None:
        if "parentTerminal" not in state:
            raise ValueError("Packaged artifact state is missing its parent terminal status")
        movement_state = {
            "schemaVersion": 1,
            "artifactClass": parent_class,
            "requiredClass": state.get("requiredClass"),
            "terminal": state.get("parentTerminal"),
            "lineageComplete": state.get("lineageComplete"),
            "history": history[:-1],
            "selectionEvidence": state.get("selectionEvidence", {}),
        }
    movement_state = validate_artifact_state(movement_state)
    if (
        movement_state["artifactClass"] != parent_class
        or movement_state["history"] != history[:-1]
        or (
            "parentTerminal" in state
            and state["parentTerminal"] != movement_state["terminal"]
        )
        or (
            "requiredClass" in state
            and state["requiredClass"] != movement_state.get("requiredClass")
        )
        or (
            "lineageComplete" in state
            and state["lineageComplete"] != movement_state.get("lineageComplete")
        )
        or (
            "selectionEvidence" in state
            and state["selectionEvidence"] != movement_state.get("selectionEvidence", {})
        )
    ):
        raise ValueError("Packaged artifact state differs from its persisted movement parent")
    if expected_approval and not movement_state["terminal"]:
        raise ValueError("An unaccepted movement cannot be packaged as approved")
    return state


def build_packaged_artifact_state(
    movement_state: dict[str, Any],
    *,
    package_class: str,
) -> dict[str, Any]:
    """Append a permitted package transition to a validated movement state."""
    validate_artifact_state(movement_state)
    if package_class not in PACKAGED_ARTIFACT_CLASSES:
        raise ValueError(f"Unknown package class: {package_class}")
    if package_class == PACKAGED_MOVEMENT and not movement_state["terminal"]:
        raise ValueError("An unaccepted movement cannot be packaged as approved")
    packaged_state = {
        "schemaVersion": 1,
        "artifactClass": package_class,
        "terminal": True,
        "approvedMovement": package_class == PACKAGED_MOVEMENT,
        "parentArtifactClass": movement_state["artifactClass"],
        "parentTerminal": movement_state["terminal"],
        "lineageComplete": movement_state.get("lineageComplete"),
        "requiredClass": movement_state.get("requiredClass"),
        "selectionEvidence": movement_state.get("selectionEvidence", {}),
        "history": [*movement_state["history"], package_class],
    }
    validate_packaged_artifact_state(packaged_state, movement_state=movement_state)
    return packaged_state


def artifact_class_gate(
    *,
    artifact_class: str,
    accepted_classes: set[str] | frozenset[str],
    gate_name: str,
) -> dict[str, Any]:
    accepted = sorted(accepted_classes)
    return {
        "gate": gate_name,
        "passed": artifact_class in accepted_classes,
        "artifactClass": artifact_class,
        "acceptedArtifactClasses": accepted,
        "rejectionReasons": (
            [] if artifact_class in accepted_classes else ["artifact_class_not_accepted"]
        ),
    }
