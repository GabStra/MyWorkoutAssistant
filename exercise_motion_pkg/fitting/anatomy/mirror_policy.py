"""Select authoritative sides for bilateral execution chains."""

import numpy as np


BILATERAL_EXECUTION_CHAINS = {
    'arms': ('shoulder', 'elbow', 'wrist', 'hand'),
    'legs': ('hip', 'knee', 'ankle', 'foot'),
}


def authoritative_mirror_sides(pinned, names, execution):
    """Use the supported chain only when the opposite chain has no contact pins."""
    if pinned is None:
        return {}
    mask = np.asarray(pinned, dtype=bool)
    if mask.ndim != 2 or mask.shape[1] != len(names):
        return {}
    index = {name: position for position, name in enumerate(names)}
    authority = {}
    for group, chain in BILATERAL_EXECUTION_CHAINS.items():
        if (execution or {}).get(group) != 'mirrored':
            continue
        supported = {}
        for side in ('left', 'right'):
            columns = [index[f'{side}_{part}'] for part in chain if f'{side}_{part}' in index]
            supported[side] = bool(np.any(mask[:, columns])) if columns else False
        if supported['left'] != supported['right']:
            authority[group] = 'left' if supported['left'] else 'right'
    return authority
