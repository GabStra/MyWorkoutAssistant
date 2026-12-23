import pytest

from exercise_motion_v2.render.legacy import ROLE_COLORS, themed


def test_player_palette_is_recoloured_and_a_missing_palette_is_refused():
    page = "const colorByRole = { grip: 0xe1e1e1,\n  pad: 0xfe6a07 }; const c = 0xffb347;"
    assert themed(page) == f"const colorByRole = {ROLE_COLORS}; const c = 0x7f3504;"
    with pytest.raises(RuntimeError):
        themed("no palette here")
