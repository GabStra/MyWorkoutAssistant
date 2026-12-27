import pytest

from exercise_library_generator_pkg.physical_requirements import issues


def item(key, kind, *capabilities):
    return dict(id=key, type=kind, capabilities=list(capabilities))


def check(name, primary=None, supports=(), other=()):
    row = dict(name=name, equipmentId=primary and primary["id"],
               requiredAccessoryEquipmentIds=[s["id"] for s in supports])
    gear = dict(equipments=[primary] if primary else [], accessoryEquipments=[*supports, *other])
    return issues(row, gear)


@pytest.mark.parametrize("name", [
    "Single-Arm Dumbbell Row", "One-Handed Dumbbell Press", "Dumbbell Goblet Squat",
    "Dumbbell Turkish Get-Up", "Dumbbell Suitcase Carry", "Dumbbell Concentration Curl",
    "Dumbbell Leg Curl", "Dumbbell Seated Leg Extension",
])
def test_one_implement_must_not_silently_double_the_load(name):
    assert check(name, item("pair", "DUMBBELLS"))
    assert not check(name, item("single", "DUMBBELL"))


@pytest.mark.parametrize("name", [
    "Single-Leg Dumbbell Romanian Deadlift", "Dumbbell Alternating Curl", "Unilateral Dumbbell Step-Up",
    "Double Dumbbell Turkish Get-Up", "Dumbbell Farmer’s Carry",
])
def test_pair_can_be_legitimate(name):
    assert not check(name, item("pair", "DUMBBELLS"))


def test_explicit_pair_is_not_one_dumbbell():
    assert check("Two Dumbbell Front Squat", item("single", "DUMBBELL"))


def test_decline_press_requires_linked_decline_setting_but_decline_push_up_does_not():
    flat = item("flat", "ACCESSORY", "ADJUSTABLE_BENCH")
    decline = item("decline", "ACCESSORY", "DECLINE_BENCH")
    pair = item("pair", "DUMBBELLS")
    assert check("Dumbbell Decline Bench Press", pair, [flat], [decline])
    assert check("Decline Bench Sit-Up", None, [flat])
    assert not check("Decline Dumbbell Press", pair, [decline])
    assert not check("Decline Push-Up", None, [flat])
    assert not check("Decline Push-Up (Bench)", None, [flat])


def test_fly_requires_two_cable_paths_and_handles_unless_single_arm():
    station = item("station", "PLATELOADEDCABLE", "SINGLE_HANDLE_ATTACHMENT", "HIGH_PULLEY")
    assert check("Cable High-to-Low Chest Fly", station)
    assert not check("Single-Arm Cable Fly", station)
    assert not check("Cable Face Pull", station)
    station["capabilities"].append("SECOND_CABLE_STATION")
    assert "DUAL_HANDLE_SUPPLY" in check("Cable Reverse Fly", station)[0]
    station["capabilities"].append("DUAL_HANDLE_SUPPLY")
    assert not check("Cable Crossover", station)


def test_transition_requires_clearance_only_on_the_linked_support():
    rings = item("rings", "ACCESSORY", "GYMNASTIC_RINGS")
    bar = item("bar", "ACCESSORY", "PULL_UP_BAR", "MUSCLE_UP_CLEARANCE")
    assert check("Ring Muscle-Up", None, [rings], [bar])
    assert not check("Bar Muscle Up", None, [bar])
    assert not check("Ring Pull-Up", None, [rings])
    assert not check("Ring Muscle-Up Support Hold", None, [rings])


def test_catalogue_bench_press_checks_the_linked_supports():
    rack = item('rack', 'ACCESSORY', 'RACKED_BAR_SUPPORT')
    bench = item('bench', 'ACCESSORY', 'ADJUSTABLE_BENCH')
    bar = item('bar', 'BARBELL')
    assert check('Incline Barbell Bench Press', bar, [bench], [rack])
    assert not check('Barbell Incline Bench Press', bar, [bench, rack])
    assert not check('Dumbbell Bench Press', item('db', 'DUMBBELLS'), [bench])


def test_rating_and_foot_restraints_belong_to_the_linked_item():
    ordinary = item("bench", "ACCESSORY", "ADJUSTABLE_BENCH")
    rated = item("box", "ACCESSORY", "IMPACT_RATED_PLATFORM")
    assert check("Bench Box Jump", None, [ordinary], [rated])
    assert not check("Box Jump", None, [rated])
    assert not check("Bench Step-Up", None, [ordinary])
    roller = item("wheel", "ACCESSORY", "CORE_ROLLER")
    straps = item("straps", "ACCESSORY", "ROLLER_FOOT_STRAPS")
    assert check("Ab Wheel Knee Tuck", None, [roller, straps])
    roller["capabilities"].append("ROLLER_FOOT_STRAPS")
    assert not check("Ab Wheel Knee Tuck", None, [roller])


@pytest.mark.parametrize("kind,invalid,valid", [
    ("BARBELL", "Barbell Lateral Raise", "Barbell Front Raise"),
    ("BARBELL", "Barbell Rear Delt Fly", "Barbell Rear Delt Row"),
    ("BARBELL", "Incline Barbell Curl", "Prone Incline Barbell Curl"),
    ("WEIGHTVEST", "Weighted Vest Side-Lying Hip Abduction", "Weighted Vest Side Plank"),
    ("WEIGHTVEST", "Weighted Vest Reverse Crunch", "Weighted Vest Crunch"),
    ("DUMBBELL", "Dumbbell Weighted Plank", "Dumbbell Plank Drag"),
    ("CARDIO_MACHINE", "Spin Bike Hover Pedaling", "Spin Bike Standing Climb"),
])
def test_load_path_and_support_review(kind, invalid, valid):
    primary = item("load", kind)
    assert check(invalid, primary)
    assert not check(valid, primary)


def test_pair_cues_do_not_confuse_limb_and_implement_count():
    gear = dict(equipments=[item("pair", "DUMBBELLS"), item("one", "DUMBBELL")])
    def flags(primary, cue):
        return issues(dict(name="Dumbbell Press", equipmentId=primary,
                           planningProfile=dict(inferred=dict(setupCue=cue))), gear)
    assert flags("pair", "Grip one dumbbell with both hands")
    assert not flags("pair", "Hold one dumbbell in each hand")
    assert flags("one", "Hold dumbbells at the shoulders")
    assert flags("one", "Hold one dumbbell per hand")
    assert not flags("pair", "Hold one dumbbell per hand")
    assert not flags("one", "Press a dumbbell with both hands")
