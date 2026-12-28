"""Conservative starting inventory for repetition-based exercise discovery.

Each support slot lists capabilities required together on one accessory. Primary
capabilities belong to the implement itself. Equipment IDs are bound at discovery
time. Categories and bodyweight estimates follow the reviewed October 2026
library (exercise_library_2026-10-14_163235.json). No user IDs are embedded.
"""


def _group(primary, category, *names, supports=(), capabilities=(), percentage=None):
    return tuple(
        {
            "name": name,
            "primary": primary,
            "supports": supports,
            "capabilities": capabilities,
            "category": category,
            "percentage": percentage,
        }
        for name in names
    )


_HEAVY = "HEAVY_COMPOUND"
_MODERATE = "MODERATE_COMPOUND"
_ISOLATION = "ISOLATION"
_FLAT = ("FLAT_BENCH",)
_INCLINE = ("INCLINE_BENCH",)
_RACK = ("RACKED_BAR_SUPPORT",)
_BAR = ("PULL_UP_BAR",)
_RINGS = ("GYMNASTIC_RINGS",)

MOVEMENTS = (
    *_group(
        "BARBELL", _HEAVY,
        "Barbell Deadlift", "Barbell Sumo Deadlift", "Barbell Bent-Over Row",
        "Barbell Pendlay Row", "Barbell Power Clean", "Barbell Clean",
    ),
    *_group(
        "BARBELL", _MODERATE,
        "Barbell Romanian Deadlift", "Barbell Stiff-Legged Deadlift",
        "Barbell Glute Bridge", "Barbell Floor Press",
    ),
    *_group(
        "BARBELL", _ISOLATION,
        "Barbell Curl", "Barbell Reverse Curl", "Barbell Shrug",
        "Barbell Overhead Triceps Extension",
    ),
    *_group("BARBELL", _HEAVY, "Barbell Back Squat", "Barbell Front Squat",
            "Barbell Overhead Press", supports=(_RACK,)),
    *_group("BARBELL", _MODERATE, "Barbell Good Morning", "Barbell Split Squat",
            "Barbell Reverse Lunge", supports=(_RACK,)),
    *_group("BARBELL", _HEAVY, "Barbell Bench Press", "Barbell Close-Grip Bench Press",
            supports=(_FLAT, _RACK)),
    *_group("BARBELL", _HEAVY, "Barbell Incline Bench Press", supports=(_INCLINE, _RACK)),
    *_group("BARBELL", _MODERATE, "Barbell Hip Thrust", supports=(_FLAT,)),
    *_group("BARBELL", _ISOLATION, "Barbell Skull Crusher", supports=(_FLAT,)),

    # One implement and a pair have distinct load semantics in the app.
    *_group(
        "DUMBBELLS", _HEAVY,
        "Dumbbell Bent-Over Row", "Dumbbell Front Squat", "Dumbbell Deadlift",
        "Dumbbell Romanian Deadlift", "Dumbbell Push Press",
    ),
    *_group(
        "DUMBBELLS", _MODERATE,
        "Dumbbell Floor Press", "Dumbbell Reverse Lunge", "Dumbbell Split Squat",
        "Dumbbell Walking Lunge", "Dumbbell Lateral Lunge",
    ),
    *_group(
        "DUMBBELLS", _ISOLATION,
        "Dumbbell Lateral Raise", "Dumbbell Front Raise", "Dumbbell Rear Delt Fly",
        "Dumbbell Bicep Curl", "Dumbbell Hammer Curl", "Dumbbell Reverse Curl",
        "Dumbbell Shrug", "Dumbbell Calf Raise",
    ),
    *_group("DUMBBELLS", _HEAVY, "Dumbbell Bench Press", supports=(_FLAT,)),
    *_group("DUMBBELLS", _MODERATE, "Dumbbell Bulgarian Split Squat",
            "Dumbbell Hip Thrust", supports=(_FLAT,)),
    *_group("DUMBBELLS", _ISOLATION, "Dumbbell Fly", "Dumbbell Skull Crusher",
            supports=(_FLAT,)),
    *_group("DUMBBELLS", _HEAVY, "Dumbbell Incline Bench Press", "Dumbbell Incline Row",
            supports=(_INCLINE,)),
    *_group("DUMBBELLS", _ISOLATION, "Dumbbell Incline Fly", "Dumbbell Incline Curl",
            supports=(_INCLINE,)),
    *_group(
        "DUMBBELL", _MODERATE,
        "Goblet Squat", "Dumbbell Deadlift", "Dumbbell Romanian Deadlift",
        "Dumbbell Reverse Lunge", "Dumbbell Split Squat", "Dumbbell Lateral Lunge",
        "Single-Arm Dumbbell Floor Press", "Single-Arm Dumbbell Overhead Press",
        "Single-Leg Dumbbell Romanian Deadlift", "Dumbbell Turkish Get-Up",
    ),
    *_group(
        "DUMBBELL", _ISOLATION,
        "Single-Arm Dumbbell Curl", "Single-Arm Dumbbell Hammer Curl",
        "Dumbbell Lateral Raise", "Dumbbell Front Raise", "Dumbbell Side Bend",
        "Dumbbell Overhead Triceps Extension", "Single-Arm Dumbbell Triceps Kickback",
    ),
    *_group("DUMBBELL", _MODERATE, "Single-Arm Dumbbell Row",
            "Single-Arm Dumbbell Bench Press", "Dumbbell Bulgarian Split Squat",
            "Dumbbell Hip Thrust", "Dumbbell Pullover", supports=(_FLAT,)),
    *_group("DUMBBELL", _MODERATE, "Single-Arm Dumbbell Incline Bench Press",
            supports=(_INCLINE,)),

    # One cable station suffices. Never infer a second pulley or attachment.
    *_group("PLATELOADEDCABLE", _ISOLATION, "Cable Rope Pushdown", "Cable Crunch",
            "Cable Straight Arm Pulldown", capabilities=("HIGH_PULLEY", "ROPE_ATTACHMENT")),
    *_group("PLATELOADEDCABLE", _MODERATE, "Cable Face Pull",
            capabilities=("HIGH_PULLEY", "ROPE_ATTACHMENT")),
    *_group("PLATELOADEDCABLE", _ISOLATION, "Cable Hammer Curl",
            capabilities=("LOW_PULLEY", "ROPE_ATTACHMENT")),
    *_group("PLATELOADEDCABLE", _MODERATE, "Cable Pull-Through",
            capabilities=("LOW_PULLEY", "ROPE_ATTACHMENT")),
    *_group("PLATELOADEDCABLE", _ISOLATION, "Cable Lateral Raise", "Cable Front Raise",
            "Cable Bicep Curl", capabilities=("LOW_PULLEY", "SINGLE_HANDLE_ATTACHMENT")),
    *_group("PLATELOADEDCABLE", _MODERATE, "Cable Pallof Press",
            capabilities=("ADJUSTABLE_PULLEY", "SINGLE_HANDLE_ATTACHMENT")),
    *_group("PLATELOADEDCABLE", _MODERATE, "Cable Pulldown",
            capabilities=("HIGH_PULLEY", "WIDE_BAR_ATTACHMENT")),
    *_group("PLATELOADEDCABLE", _ISOLATION, "Cable Reverse Curl",
            capabilities=("LOW_PULLEY", "STRAIGHT_BAR_ATTACHMENT")),

    *_group(None, _HEAVY, "Pull-Up", "Chin-Up", supports=(_BAR,), percentage=100.0),
    *_group(None, _MODERATE, "Hanging Knee Raise", supports=(_BAR,), percentage=35.0),
    *_group(None, _MODERATE, "Hanging Leg Raise", supports=(_BAR,), percentage=45.0),
    *_group(None, _HEAVY, "Ring Pull-Up", "Ring Chin-Up", "Ring Dip",
            supports=(_RINGS,), percentage=100.0),
    *_group(None, _MODERATE, "Ring Row", supports=(_RINGS,), percentage=60.0),
    *_group(None, _MODERATE, "Ring Push-Up", supports=(_RINGS,), percentage=70.0),
    *_group(None, _MODERATE, "Elevated Ring Row", supports=(_RINGS, _FLAT), percentage=85.0),
    *_group(None, _MODERATE, "Incline Push-Up", supports=(_FLAT,), percentage=55.0),
    *_group(None, _MODERATE, "Bulgarian Split Squat", "Bench Dip",
            supports=(_FLAT,), percentage=75.0),
    *_group(None, _MODERATE, "Nordic Hamstring Curl",
            supports=(("NORDIC_CURL_SUPPORT",),), percentage=65.0),
    *_group(None, _MODERATE, "Ab Wheel Rollout", supports=(("CORE_ROLLER",),), percentage=55.0),
    *_group("WEIGHTVEST", _MODERATE, "Weighted Vest Squat", "Weighted Vest Reverse Lunge",
            percentage=100.0),
    *_group("WEIGHTVEST", _MODERATE, "Weighted Vest Push-Up", percentage=64.0),
    *_group("WEIGHTVEST", _HEAVY, "Weighted Vest Pull-Up", supports=(_BAR,), percentage=100.0),
    *_group("WEIGHTVEST", _HEAVY, "Weighted Vest Ring Dip", supports=(_RINGS,), percentage=100.0),
    *_group("WEIGHTVEST", _MODERATE, "Weighted Vest Ring Row", "Weighted Vest Ring Push-Up",
            supports=(_RINGS,), percentage=64.0),
)
