"""Integrity manifests for native blocks and older per-week exports."""
import hashlib
import json
from pathlib import Path

from .domain_ops import _iter_exercise_components
from .json_io import write_json_atomic


def _week_path(first, ordinal):
    return first if ordinal == 1 else first.with_suffix(f'.week-{ordinal:02d}.json')


def _entry(path, label):
    audit = path.with_suffix('.audit.json')
    for sibling in (path, audit):
        if sibling.is_symlink() or not sibling.is_file():
            raise ValueError(f'Missing or unsafe weekly plan or audit: {sibling.name}')
    return dict(label=label, filename=path.name,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                auditSha256=hashlib.sha256(audit.read_bytes()).hexdigest())


def _validate_weeks(packages, labels):
    seen = set()
    baseline = None
    for package, label in zip(packages, labels, strict=True):
        if not isinstance(label, str) or not label.strip():
            raise ValueError('Every week needs a nonempty label.')
        signatures = []
        for day in package['workouts']:
            for key in ('id', 'globalId'):
                identity = day.get(key)
                if identity is not None:
                    if identity in seen:
                        raise ValueError(f'Weekly plans reuse workout identity {identity}.')
                    seen.add(identity)
            slots = [(item['exerciseDefinitionId'], item['exerciseType'], item.get('equipmentId'))
                     for item in _iter_exercise_components({'workouts': [day]})]
            signatures.append((day['name'], slots))
        if not signatures:
            raise ValueError('A weekly plan must contain workouts.')
        if baseline is not None and signatures != baseline:
            raise ValueError('Weekly plans must preserve sessions and exercise identities in order.')
        baseline = signatures


def check_weekly_outputs(filepath, count):
    """Check every companion path before replacing an explicitly named first package."""
    first = Path(filepath)
    paths = [first.with_suffix('.weeks.json')]
    for ordinal in range(2, count + 1):
        path = _week_path(first, ordinal)
        paths.extend([path, path.with_suffix('.audit.json')])
    for path in paths:
        if path.is_symlink() or path.exists():
            raise FileExistsError(f'Weekly plan output already exists: {path}')


def write_weekly_packages(filepath, packages, labels, audits, progression=None):
    """The caller saves the first plan and audit. Publish the manifest last."""
    if not packages or len(packages) != len(labels) or len(packages) != len(audits):
        raise ValueError('Provide a package, label and audit for every week.')
    _validate_weeks(packages, labels)
    first = Path(filepath)
    if first.is_symlink() or not first.is_file():
        raise ValueError('The first weekly plan must already be saved.')
    rows = [dict(label=label, filepath=str(_week_path(first, i)))
            for i, label in enumerate(labels, 1)]
    if len(rows) == 1 and progression is None:
        return rows
    manifest = first.with_suffix('.weeks.json')
    first_entry = _entry(first, labels[0])
    outputs = {}
    for row, package, audit in zip(rows[1:], packages[1:], audits[1:], strict=True):
        path = Path(row['filepath'])
        outputs[path] = package
        outputs[path.with_suffix('.audit.json')] = audit
    check_weekly_outputs(filepath, len(rows))
    for path, data in outputs.items():
        write_json_atomic(path, data)
    weeks = [first_entry] + [_entry(Path(row['filepath']), row['label']) for row in rows[1:]]
    write_json_atomic(manifest, dict(weeks=weeks, weeklyProgression=progression))
    return rows


def write_native_manifest(filepath, labels):
    first = Path(filepath)
    check_weekly_outputs(first, 1)
    write_json_atomic(first.with_suffix('.weeks.json'),
                      dict(nativeBlock=_entry(first, labels[0]), labels=labels))


def _read_manifest(filepath):
    first = Path(filepath)
    manifest = first.with_suffix('.weeks.json')
    if manifest.is_symlink():
        raise ValueError('Weekly manifest cannot be a symbolic link.')
    if not manifest.exists():
        return [], None
    data = json.loads(manifest.read_text(encoding='utf-8'))
    if isinstance(data, dict) and 'nativeBlock' in data:
        labels = data.get('labels')
        if not isinstance(labels, list) or not labels or data['nativeBlock'] != _entry(first, labels[0]):
            raise ValueError('Weekly plan or audit changed after export.')
        audit = json.loads(first.with_suffix('.audit.json').read_text(encoding='utf-8'))
        progression = audit['weeklyProgression']
        if labels != [week['label'] for week in progression] or len(labels) != len(audit['weeklyAudits']):
            raise ValueError('Invalid native weekly manifest.')
        return [dict(label=label, native=True, filepath=str(first)) for label in labels], progression
    weeks = data.get('weeks') if isinstance(data, dict) else None
    if not isinstance(weeks, list) or not weeks:
        raise ValueError('Invalid weekly manifest.')
    rows = []
    for ordinal, week in enumerate(weeks, 1):
        # Labels and manifest-controlled values never enter a filesystem path.
        path = _week_path(first, ordinal)
        if (not isinstance(week, dict) or week.get('filename') != path.name
                or not isinstance(week.get('label'), str) or not week['label'].strip()):
            raise ValueError(f'Invalid weekly manifest entry {ordinal}.')
        if _entry(path, week['label']) != week:
            raise ValueError(f'Weekly plan or audit changed after export for week {ordinal}.')
        rows.append(dict(label=week['label'], filepath=str(path)))
    return rows, data.get('weeklyProgression')


def read_weekly_packages(filepath):
    """Return all weeks in order, or an empty list for a standalone plan."""
    return _read_manifest(filepath)[0]


def read_weekly_progression(filepath):
    return _read_manifest(filepath)[1]
