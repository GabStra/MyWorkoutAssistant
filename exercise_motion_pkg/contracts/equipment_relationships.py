"""Definition-level hand and implement relationships, independent of geometry."""
from ..contract_authority import contract_field_authority


HAND_RELATIONSHIPS = {'rigid_pair', 'independent', 'single', 'none', 'unknown'}


def normalized_equipment_relationships(contract):
    """Resolve only explicit equipment facts and structural field dependencies."""
    context = contract.get('motionContext')
    primary = context.get('primaryEquipment') if isinstance(context, dict) else None
    kind = str(primary.get('type') or '').upper() if isinstance(primary, dict) else ''
    required = contract.get('requiredEquipment')
    required = [required] if isinstance(required, str) else required
    required = required if isinstance(required, (list, tuple, set)) else []
    required_kinds = {
        str(value).strip().upper()
        for value in required or []
        if isinstance(value, str) and str(value).strip()
    }
    relationship = contract.get('handRelationship')
    support_mode = contract.get('implementSupportMode')
    updates = {}
    # Equipment count and explicitly named acting-arm count outrank model guesses.
    if kind in {'DUMBBELLS', 'KETTLEBELLS'} or required_kinds.intersection(
        {'DUMBBELLS', 'KETTLEBELLS'}
    ):
        relationship = 'independent'
        updates['handRelationship'] = relationship
        updates['implementSupportMode'] = 'none'
    elif kind in {'DUMBBELL', 'KETTLEBELL'}:
        authority = contract_field_authority(str(contract.get('exerciseName') or ''), {},
                                             motion_context=contract.get("motionContext"))
        if authority.get('actingArmCount', {}).get('value') == 2:
            relationship = 'rigid_pair'
            updates.update(handRelationship=relationship, implementSupportMode='hands_only')
        elif authority.get('actingArmCount', {}).get('value') == 1:
            relationship = 'single'
            updates['handRelationship'] = relationship
            updates['implementSupportMode'] = 'none'
    if support_mode == 'hands_only' and relationship in {'independent', 'single', 'none'}:
        updates['implementSupportMode'] = 'none'
    return updates


def declared_hand_relationship(contract):
    contract = contract if isinstance(contract, dict) else {}
    relationship = normalized_equipment_relationships(contract).get('handRelationship', contract.get('handRelationship'))
    if isinstance(relationship, str) and relationship in HAND_RELATIONSHIPS and relationship != 'unknown':
        return relationship
    context = contract.get('motionContext') or {}
    primary = context.get('primaryEquipment') or {}
    kind = str(primary.get('type') or '').upper()
    if kind in {'DUMBBELLS', 'KETTLEBELLS'}:
        # Separate implements do not imply symmetric hand trajectories.
        return 'independent'
    return 'unknown'


def contract_requires_single_object_two_hand_grasp(contract):
    """Whether an explicit contract makes one held object part of acceptance.

    This is deliberately based on contract structure, not an exercise name and
    not merely ``rigid_pair``: a pair of hands can be constrained without a
    shared implement.  A singular primary implement plus a hands-only,
    rigid-pair contract is the explicit one-object/two-hand declaration.
    """
    contract = contract if isinstance(contract, dict) else {}
    context = contract.get("motionContext")
    primary = context.get("primaryEquipment") if isinstance(context, dict) else None
    kind = str(primary.get("type") or "").strip().upper() if isinstance(primary, dict) else ""
    return bool(
        kind in {"BARBELL", "DUMBBELL", "KETTLEBELL", "MEDICINE_BALL"}
        and declared_hand_relationship(contract) == "rigid_pair"
        and str(contract.get("implementSupportMode") or "").casefold() == "hands_only"
    )
