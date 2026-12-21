"""Frame-local positional pins from already-materialized contact evidence."""

import numpy as np

from ...contact_exposures import contact_frame_bounds, is_stationary_contact
from ...support_contacts import motion_support_contacts


def observed_contact_pins(names, count, support_evidence):
    pinned = np.zeros((count, len(names)), dtype=bool)
    for contact in motion_support_contacts(support_evidence):
        if contact.get('contactState') == 'heel_only':
            # Heel-only is not a pin in this shoe model. Skip it so other
            # observed plants can still constrain the retained interval.
            continue
        if (contact.get('verticalOnly') is True
                or (contact.get('contactState') == 'toe_only'
                    and contact.get('verticalOnly') is not False)):
            # Height-only contacts constrain the surface normal. They must not
            # become full XYZ pins in the sequence-wide tangential projector.
            continue
        if not is_stationary_contact(contact):
            continue
        name = str(contact.get('jointName', ''))
        if name not in names:
            continue
        start, end = contact_frame_bounds(contact, count)
        pinned[start:end+1, names.index(name)] = True
        # Preserve the legacy paired endpoint mask for full-sole contacts.
        # Native material fitting later removes the implicit ankle sibling
        # together with the raw foot pin, unless an independent ankle row owns it.
        if (contact.get('contactState') == 'full_sole'
                and name.endswith(('_ankle', '_foot'))):
            for part in ('ankle', 'foot'):
                sibling = name.split('_')[0]+'_'+part
                if sibling in names:
                    pinned[start:end+1, names.index(sibling)] = True
    return pinned
