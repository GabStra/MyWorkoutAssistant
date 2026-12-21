"""Recognize an explicit close standing bar hinge instruction."""


def close_bar_hinge_required(payload):
    """Apply the close path only to an explicit standing hinge instruction."""
    import re
    from ...equipment_scene import equipment_kind

    contract = payload.get('exerciseMotionContract') or {}
    policy = payload.get('canonicalExecution') or {}
    action = ' '.join(str(item) for item in [contract.get('definingAction') or '',
                                             *(contract.get('requiredPhases') or [])])
    if (equipment_kind(contract) != 'BARBELL' or contract.get('implementSupportMode') != 'hands_only'
            or policy.get('stance') != 'stationary_bilateral' or policy.get('torso') != 'sagittal'
            or policy.get('legs') != 'mirrored' or policy.get('arms') != 'mirrored'
            or not re.search(r'\bclose to (?:the |your )?(?:legs|shins|thighs)\b', action, re.I)
            or not re.search(r'\bstand(?:ing)?\b', action, re.I)
            or not re.search(r'\bhing(?:e|ing)\b', action, re.I)):
        return False
    return True
