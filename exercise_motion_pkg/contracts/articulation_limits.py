"""Shared source articulation tolerances, contact limit and open-seam receipt interpretation."""

SOURCE_ARTICULATION_ENVELOPE_TOLERANCE_DEGREES = 1.0
SOURCE_ARTICULATION_MAX_PREVENTED_EXCESS_DEGREES = 5.0
SOURCE_ARTICULATION_FIT_ALLOWANCE_DEGREES = (
    SOURCE_ARTICULATION_ENVELOPE_TOLERANCE_DEGREES
    + SOURCE_ARTICULATION_MAX_PREVENTED_EXCESS_DEGREES
)
SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO = .85
# Under required support, contact residuals are ~50× articulation at weight 500;
# raise the soft hinge/head floors so LS cannot invent repair_articulation_distortion.
SUPPORT_ARTICULATION_FIT_WEIGHT = 8000.
KEYFRAME_CONTACT_LIMIT_METERS = .0005


def intentional_open_loop_seam(payload):
    """Fit kept an otherwise-valid body with an honest non-continuous wrap."""
    report = payload.get('controlledMotionFit') or {}
    return bool(
        report.get('applied')
        and (
            report.get('reason') == 'validated_controlled_motion_open_seam'
            or report.get('loopSeamOpen') is True
        )
    )
