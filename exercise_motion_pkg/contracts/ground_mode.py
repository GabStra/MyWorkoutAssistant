"""Floor support permission for the selected ground mode."""


def ground_contact_mode_allows_floor_support(ground_contact_mode: str | None) -> bool:
    return str(ground_contact_mode or "unknown").strip().casefold() != "none"
