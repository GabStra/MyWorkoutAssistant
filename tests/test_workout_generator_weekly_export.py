"""Week bundles retain the reviewed JSON and never follow arbitrary manifest paths."""
import copy
import json
from pathlib import Path

import pytest

from workout_generator_pkg.weekly_export import (
    read_weekly_packages, read_weekly_progression, write_weekly_packages,
)


def inputs(tmp_path, count=2):
    packages, audits, labels = [], [], []
    for i in range(count):
        label = f'Week {i + 1}'
        labels.append(label)
        exercise = dict(id=f'ex{i}', type='Exercise', exerciseDefinitionId='press', exerciseType='WEIGHT',
                        equipmentId='bar', progressionMode='DOUBLE_PROGRESSION', requiresLoadCalibration=True,
                        loadHistoryPolicy='NONE', sets=[dict(id=f's{i}', type='WeightSet', reps=8 + i)])
        day = dict(name='A', id=f'w{i}', globalId=f'g{i}', workoutComponents=[exercise])
        packages.append(dict(schemaVersion=2, name=label, workouts=[day]))
        audits.append(dict(issues=[], errors=[], workouts=[dict(durationEstimate=dict(seconds=300 + i))]))
    first = tmp_path / 'base.json'
    first.write_text(json.dumps(packages[0]))
    first.with_suffix('.audit.json').write_text(json.dumps(audits[0]))
    return first, packages, labels, audits


def test_separate_native_plans_and_audits_roundtrip(tmp_path):
    first, packages, labels, audits = inputs(tmp_path)
    labels[1] = 'Build / speed'
    original = copy.deepcopy(packages)
    progression = [dict(label=label, changes=[]) for label in labels]
    rows = write_weekly_packages(first, packages, labels, audits, progression)
    assert rows == read_weekly_packages(first)
    assert read_weekly_progression(first) == progression
    assert packages == original
    assert [row['label'] for row in rows] == labels
    for i, row in enumerate(rows):
        path = Path(row['filepath'])
        assert path.parent == tmp_path
        assert json.loads(path.read_text()) == original[i]
        assert json.loads(path.with_suffix('.audit.json').read_text()) == audits[i]


def test_standalone_export_and_explicit_single_week(tmp_path):
    args = inputs(tmp_path, 1)
    first = args[0]
    assert len(write_weekly_packages(*args)) == 1
    assert read_weekly_packages(first) == []
    assert read_weekly_progression(first) is None
    progression = [dict(label=args[2][0], changes=[])]
    rows = write_weekly_packages(*args, progression=progression)
    assert read_weekly_packages(first) == rows
    assert read_weekly_progression(first) == progression


@pytest.mark.parametrize('name', ['base.json', 'base.audit.json', 'base.week-02.json', 'base.week-02.audit.json'])
def test_modified_plan_or_evidence_rejects_reuse(tmp_path, name):
    args = inputs(tmp_path)
    write_weekly_packages(*args)
    (tmp_path / name).write_text('{}')
    for read in (read_weekly_packages, read_weekly_progression):
        with pytest.raises(ValueError, match='changed after export'):
            read(args[0])


@pytest.mark.parametrize('field', ['id', 'globalId', 'movement'])
def test_collision_or_changed_movement_fails_before_publication(tmp_path, field):
    first, packages, labels, audits = inputs(tmp_path)
    day = packages[1]['workouts'][0]
    if field == 'movement':
        day['workoutComponents'][0]['exerciseDefinitionId'] = 'another'
    else:
        day[field] = packages[0]['workouts'][0][field]
    with pytest.raises(ValueError):
        write_weekly_packages(first, packages, labels, audits)
    assert not first.with_suffix('.weeks.json').exists()
    assert not first.with_suffix('.week-02.json').exists()


def test_manifest_cannot_select_another_plan(tmp_path):
    args = inputs(tmp_path)
    write_weekly_packages(*args)
    manifest = args[0].with_suffix('.weeks.json')
    data = json.loads(manifest.read_text())
    data['weeks'][1]['filename'] = '../other.json'
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='Invalid weekly manifest entry'):
        read_weekly_packages(args[0])


def test_existing_sibling_is_not_overwritten(tmp_path):
    args = inputs(tmp_path)
    existing = tmp_path / 'other.json'
    existing.write_text('other file')
    (tmp_path / 'base.week-02.audit.json').symlink_to(existing)
    with pytest.raises(FileExistsError):
        write_weekly_packages(*args)
    assert existing.read_text() == 'other file'
    assert read_weekly_packages(args[0]) == []
    assert not (tmp_path / 'base.week-02.json').exists()
