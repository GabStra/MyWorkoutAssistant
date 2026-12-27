"""Offline movement cue index. Similarity is a retrieval hint, never a clearance or credit."""
import re

MODEL = 'Qwen/Qwen3-Embedding-0.6B'
REVISION = '97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3'
DIMENSION = 1024


def cues(definitions):
    result = {}
    for ref, definition in definitions.items():
        hints = (definition.get('planningProfile') or {}).get('inferred') or {}
        fields = [hints.get(k) for k in ('setupCue', 'executionCue', 'jointAction')]
        if all(isinstance(v, str) and v.strip() for v in fields[:2]):
            result[ref] = ' '.join(v for v in fields if isinstance(v, str) and v.strip())
    return result


def index_vectors(texts, encode=None):
    from .semantic_retrieval import cached_vectors
    return cached_vectors(list(texts), MODEL, REVISION, DIMENSION, encode)


def neighbors(definitions, candidates):
    """Rank the full admissible cue set before any menu screening. Never infer missing cues."""
    texts = cues(definitions)
    if len(texts) < 2:
        return {}
    vectors = index_vectors(texts.values())
    if vectors is None:
        return {}
    indices = [i for i, ref in enumerate(texts) if ref in candidates]
    refs = [ref for ref in texts if ref in candidates]
    terms = [set(re.findall(r'\w+', texts[r].casefold())) for r in refs]
    matrix = vectors[indices] @ vectors[indices].T
    peers = {}
    for i, ref in enumerate(refs):
        scores = {other: float(matrix[i, j]) + len(terms[i] & terms[j]) / max(1, len(terms[i] | terms[j]))
                  for j, other in enumerate(refs) if i != j}
        peers[ref] = sorted(scores, key=lambda r: (-scores[r], r))[:4]
    return peers


def repeated_actions(refs, candidates, peers):
    """Require reciprocal retrieval and structured compatibility in both directions."""
    from .menu_scheduling import _comparable_action
    from .menu_stimulus import _positions

    def positions(row):
        return set(_positions(row, {'biceps', 'triceps'}))

    return [[a, b] for a in sorted(refs) for b in peers.get(a, ())
            if a < b and b in refs and a in peers.get(b, ())
            and _comparable_action(candidates[a], candidates[b])
            and _comparable_action(candidates[b], candidates[a])
            and positions(candidates[a]) == positions(candidates[b])]


def alternatives(detailed, candidates, peers):
    """Retrieve for comparison only. An actual swap still needs the stricter execution checks."""
    from .menu_screening import _hints

    result = {}
    for ref in sorted(detailed):
        for other in peers.get(ref, ()):
            if other in detailed:
                continue
            row = candidates[other]
            history = row.get('trainingEvidence') or {}
            if (history.get('loadSuitabilityConcerns') or history.get('relatedCeilingRisk')
                    or (history.get('loadHeadroom') or {}).get('observedAtCurrentEquipmentMaximum')):
                continue
            source = candidates[ref]
            patterns = set(_hints(source).get('patterns', ())) - {'other', 'isolation'}
            if (source.get('exerciseType') == row.get('exerciseType')
                    and source.get('exerciseCategory') == row.get('exerciseCategory')
                    and source.get('creditsPerWorkingSet')
                    and source['creditsPerWorkingSet'] == row.get('creditsPerWorkingSet')
                    and patterns.intersection(_hints(row).get('patterns', ()))):
                result[ref] = other
                break
    return result
