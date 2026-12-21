"""Material patch roles and required registration evidence for each foot region."""

# A shoe contact region may be approximate under a rolling/pivoting foot: the
# named ground-facing patch keeps a stationary material point while the rest of
# the shoe lifts or rotates. These maps connect the observed contact state to the
# anatomical region that owns the measurement and to the texture patches that
# must stay identifiable. They are region labels, never world-XYZ claims.
FOOT_MATERIAL_REGION_ROLES = {
    'full_sole': 'full_sole',
    'toe_only': 'forefoot',
    'forefoot': 'forefoot',
    'heel_only': 'heel',
}
FOOT_MATERIAL_REGION_PARTS = {
    'full_sole': ('heel', 'toe'),
    'forefoot': ('toe',),
    'heel': ('heel',),
}


def foot_material_region_role(contact_state):
    """Map a dense contact state to the region a material measurement owns."""
    return FOOT_MATERIAL_REGION_ROLES.get(str(contact_state or '').casefold())


def material_episode_scene_registered(episode):
    """Return whether the region's tracked shoe patches were scene-registered.

    A full-sole episode needs both heel and toe texture registered. A
    region-only (rolling toe or heel) episode needs only the patch that owns the
    named ground-facing region; the other patch legitimately rotates or lifts.
    """
    if not isinstance(episode, dict):
        return False
    role = str(episode.get('regionRole') or 'full_sole')
    parts = FOOT_MATERIAL_REGION_PARTS.get(role)
    if parts is None:
        return False
    return all(isinstance(episode.get(part), dict)
               and episode[part].get('reference') == 'registered_scene'
               for part in parts)
