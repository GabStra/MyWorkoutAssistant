"""Exercise labels are not identities. Only newly generated definitions are renamed."""
import re


def _title(text: str) -> str:
    acronyms = {"TRX", "RDL", "EZ", "HIIT", "YTW", "V", "T", "W", "Y", "L"}

    def word(match):
        token = match.group()
        if token.lower() == "s" and match.start() and text[match.start() - 1] in ("'", "’"):
            return "s"
        if token.upper() in acronyms:
            return token.upper()
        if match.start() and token.lower() in {"with", "on", "to", "of", "the", "and", "in"}:
            return token.lower()
        if not token.isupper() and any(letter.isupper() for letter in token[1:]):
            return token
        return token.capitalize()

    return re.sub(r"[^\W\d_]+", word, text)


def definition_name(name: str) -> str:
    """Format movement terminology, retaining equipment count, posture and grip."""
    text = " ".join(name.split())
    text = re.sub(r"\bDBs?\b", "Dumbbell", text, flags=re.I)
    text = re.sub(r"\bDumbbell (Supinated|Pronated|Neutral-Grip) Curl\b",
                  r"\1 Dumbbell Curl", text, flags=re.I)
    text = re.sub(r"\bBicep\b", "Biceps", text, flags=re.I)
    text = re.sub(r"\bTricep\b", "Triceps", text, flags=re.I)
    text = re.sub(r"\bWoodchopper\b", "Woodchop", text, flags=re.I)
    text = re.sub(r"(?<!\bReverse )\bNordic Curl\b", "Nordic Hamstring Curl", text, flags=re.I)
    text = re.sub(r"\b(Dumbbell|Barbell) (Incline|Decline) Bench Press\b",
                  r"\2 \1 Bench Press", text, flags=re.I)
    suffix = re.search(r" \((Dumbbell Pair|Single Dumbbell)(?:, Adjustable Bench)?\)$", text, re.I)
    if suffix and re.search(r"\bDumbbell\b", text[:suffix.start()], re.I):
        text = text[:suffix.start()]
        if suffix[1].lower() == "single dumbbell" and not re.search(r"\bSingle[- ]Dumbbell\b", text, re.I):
            text = re.sub(r"\bDumbbell\b", "Single-Dumbbell", text, count=1, flags=re.I)
    return _title(text)


def contains_programming(name: str) -> bool:
    """Reject explicit dose syntax without rejecting 90-degree or 1.5-rep variants."""
    return bool(re.search(
        r"\b(?:RPE|RIR|Tempo)\s*[:=]?\s*\d|\b\d+\s*[x×]\s*\d|"
        r"\b\d+(?:[.,]\d+)?\s*(?:kg|lbs?|sets|reps|seconds|sec)\b", name, re.I))


def name_key(name: str) -> str:
    return re.sub(r"[^\w]+", " ", definition_name(name).casefold()).strip()


def setup_name_key(name, equipment_type):
    key = name_key(name)
    if equipment_type == 'DUMBBELL':
        return re.sub(r'\bsingle dumbbell\b', 'dumbbell', key)
    return key


def alias_matches(name, definitions, equipments=(), *, source=None):
    """Fallback only after exact lookup. Return all hits so ambiguity still blocks."""
    key = name_key(name)
    if not key:
        return []
    keyed = [(item, name_key(item['name'])) for item in definitions]
    canonical = [item for item, candidate in keyed if candidate == key]
    if canonical or 'dumbbell' not in key:
        return canonical
    # Quantity is redundant only for a verified single implement. Never broaden
    # a pair request or a normal spelling match to include one-implement variants.
    if re.search(r'\b(?:dual|pair|two|double|dbs|dumbbells)\b', f"{name} {source or ''}", re.I):
        return []
    singles = {e['id'] for e in equipments if e.get('type') == 'DUMBBELL'}
    base = setup_name_key(name, 'DUMBBELL')
    return [item for item, _ in keyed if item.get('equipmentId') in singles
            and setup_name_key(item['name'], 'DUMBBELL') == base]


# Only compare a source variant against the same underlying movement. Do
# not extract words from arbitrary cues, or combine contradictory variants.
_VARIANTS = (
    ("Alternating", "Simultaneous"),
    ("Seated", "Standing", "Kneeling", "Lying"),
    ("Single-Arm", "Double-Arm"),
    ("Single-Leg", "Double-Leg"),
    ("Supinated", "Pronated", "Neutral-Grip"),
)


def _variant_label(label, source):
    source = re.sub(r"\b(Single|Double|Neutral) (Arm|Leg|Grip)\b", r"\1-\2", source)
    additions = []
    for group in _VARIANTS:
        spoken = [value for value in group if value in source.split()]
        if not spoken:
            continue
        if len(spoken) > 1 or any(value in label.split() and value not in spoken for value in group):
            return label
        if spoken[0] not in label.split():
            additions.append(spoken[0])
    if not additions:
        return label
    words = [word for word in source.split() if word not in additions]

    # "Curl" and "Biceps Curl" are equivalent here, not Hammer/Reverse Curl.
    def base(text):
        return re.sub(r"\bBiceps Curl$", "Curl", text)

    if base(" ".join(words)) != base(label):
        return label
    if {"Supinated", "Pronated", "Neutral-Grip"}.intersection(additions):
        label = base(label)
    return " ".join([*additions, label])


def prescription_fields(definition, source_name=None):
    """Keep library identity intact. Only use variant evidence from a movement heading."""
    original = definition["name"]
    label = definition_name(original)
    if source_name:
        label = _variant_label(label, definition_name(source_name))
    return {"nameOverride": label} if label != original else {}
