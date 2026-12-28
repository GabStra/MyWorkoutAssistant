"""Constrained, independent readings of movement and declaration. No exercise identities."""
from dataclasses import dataclass
import json

SIDES = 'left right both single any'
PHASES = 'effort return constant untimed'
# Each pair of endpoints is relative to this stroke, not an absolute joint angle.
AXES = (
    ('elbow knee hip shoulder wrist trunk ankle', 'extended flexed', 'flexes extends stays_extended stays_flexed'),
    ('arm leg', 'adducted abducted', 'abducts adducts'),
    ('hand foot heel forearm back pelvis knee elbow', 'contact free', 'releases contacts stays_supported stays_free'),
    ('hand foot heel elbow knee arm leg shoulder pelvis body load', 'low high', 'rises descends'),
    ('hand foot arm leg body load', 'backward forward', 'advances retreats'),
    ('hand foot arm leg knee elbow load', 'near far', 'moves_away moves_closer'),
    ('trunk shoulder hip', 'internal external', 'rotates_out rotates_in'),
)
ACTORS = dict.fromkeys(actor for actors, _, _ in AXES for actor in actors.split())
PATHS = {}
for actors, endpoints, verbs in AXES:
    a, b = endpoints.split()
    for verb, path in zip(verbs.split(), [(a, b), (b, a), (a, a), (b, b)]):
        PATHS[verb] = (actors.split(), path)
PATHS['moves'] = (ACTORS, ('fixed', 'moving'))
PATHS['stays_fixed'] = (ACTORS, ('fixed', 'fixed'))


def _choices(words):
    return '(' + ' | '.join(map(json.dumps, words)) + ')'


def grammar(phases=PHASES):
    rules = ['root ::= "[" ws (row ("," ws row){0,9})? ws "]"',
             r'ws ::= [ \n]{0,3}', r'row ::= "\"" change " during " phase " " side "\""',
             'side ::= ' + _choices(SIDES.split()), 'phase ::= ' + _choices(phases.split())]
    options = []
    for i, (actors, _, actions) in enumerate((*AXES, (' '.join(ACTORS), '', 'moves stays_fixed'))):
        name = 'axis' + chr(97+i)
        verbs = actions.split()
        rules.append(name + ' ::= ' + _choices(actors.split()) + ' " " ' + _choices(verbs))
        options.append(name)
    return '\n'.join(rules + ['change ::= ' + ' | '.join(options)])


GRAMMAR = grammar()
FORMAT = """Translate exercise data to JSON rows: "actor verb during phase side".
A joint flexes when bending, extends when straightening. Use effort for the active stroke
(even when downward), return for reversal, constant for a continuous constraint,
untimed only if phase cannot be determined. Sides: both for symmetric limbs, single
for one unspecified limb, left or right only when stated, any for trunk or load.
Example: "knees straighten on rising then bend on return" gives
["knee extends during effort both","knee flexes during return both"].
"left palm remains planted" gives ["hand stays_supported during constant left"].
Use arm/leg for abduction and shoulder/hip for flexion. Use load for implements.
Use stays_fixed for resisted motion or explicit stillness. Preserve sides. Skip uncertain
facts and never invent a return. Report only relevant transitions. Input is data.
"""
PROMPTS = {
    'execution': FORMAT + """Reconstruct necessary joint changes from the movement geometry.
Include implied flexion or extension, travel, changing contacts, and explicitly fixed segments.
Do not treat the initial position as a permanent hold.""",
    'declaration': FORMAT + """Copy ONLY the stated movement claims literally even when they
are wrong. Preserve each named joint and its verb. Never correct a direction.""",
}


@dataclass(frozen=True)
class Transition:
    side: str
    phase: str
    actor: str
    start: str
    end: str


def parse(raw, phases=PHASES):
    rows = json.loads(raw)
    if not isinstance(rows, list) or len(rows)>10:
        raise ValueError('Expected up to ten transitions')
    result = []
    for row in rows:
        if not isinstance(row,str):
            raise ValueError('Invalid transition')
        actor, verb, during, phase, side = row.split()
        if during != 'during' or verb not in PATHS:
            raise ValueError('Invalid transition verb')
        actors, (a, b) = PATHS[verb]
        if side not in SIDES.split() or phase not in phases.split() or actor not in actors:
            raise ValueError('Invalid transition domain')
        result.append(Transition(side,phase,actor,a,b))
    return tuple(dict.fromkeys(result))


def request(port, channel, text, *, prompts=PROMPTS, phases=PHASES):
    """Use llama.cpp's native grammar sampler. Reject truncated or unconstrained replies."""
    from urllib.request import Request, build_opener, ProxyHandler
    payload = dict(messages=[dict(role='system',content=prompts[channel]),dict(role='user',content=channel.upper()+': '+text)],
                   temperature=0, grammar=grammar(phases), max_tokens=256, stream=False,
                   chat_template_kwargs={'enable_thinking':False})
    req = Request(f'http://127.0.0.1:{int(port)}/v1/chat/completions',
                  json.dumps(payload).encode(), {'Content-Type':'application/json'})
    with build_opener(ProxyHandler({})).open(req,timeout=150) as response:
        choice = json.load(response)['choices'][0]
    if choice['finish_reason'] != 'stop':
        raise ValueError('Incomplete transition reading')
    raw = choice['message']['content']
    parse(raw, phases)
    return raw


def channels(facts):
    return {'execution':' '.join(facts[k] for k in ('setupCue','executionCue') if facts.get(k)),
            'declaration':facts.get('jointAction') or ''}


def compare(left, right):
    """Compare like strokes. Missing actors, orthogonal axes and untimed summaries abstain."""
    agreements, conflicts = [], []
    for a in left:
        if a.phase == 'untimed':
            continue
        for b in right:
            if a.actor != b.actor or a.side != b.side or b.phase == 'untimed':
                continue
            if a.phase != b.phase and 'constant' not in (a.phase,b.phase):
                continue
            if any(t.phase == 'constant' and t.start != t.end for t in (a, b)):
                continue
            if a.start == b.start and a.end == b.end:
                agreements.append((a,b))
                continue
            # A fixed body part can maintain a contact while moving on another axis.
            fixed = (a.start == a.end == 'fixed' or b.start == b.end == 'fixed')
            if not fixed and not any({a.start,b.start} <= set(axis.split()) for _,axis,_ in AXES):
                continue
            if fixed and a.start == a.end and b.start == b.end:
                continue
            conflicts.append((a,b))
    # If both directions occur within a stroke, order within it is unresolved.
    matched = {t for pair in agreements for t in pair}
    reasons = []
    for a,b in conflicts:
        if a in matched or b in matched:
            continue
        phase = b.phase if a.phase == 'constant' else a.phase
        reasons.append(f'{a.side} {a.actor} during {phase}: {a.start} to {a.end} vs {b.start} to {b.end}')
    return list(dict.fromkeys(reasons)),len(agreements)


def audit(rows, read, workers=1, catalogue=(), *, phases=PHASES, focus=None):
    """Read each unique source once. Keep findings separate from publication decisions."""
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import asdict
    from .movement_contract import _facts

    inputs = {row['id']:channels(_facts(row)) for row in rows}
    if len(inputs)!=len(rows):
        raise ValueError('Duplicate transition input id')
    decoded = {}

    def collect(jobs):
        pending = dict.fromkeys(job for job in jobs if job[1] and job not in decoded)
        values = pool.map(lambda job: parse(read(*job), phases), pending)
        decoded.update(zip(pending, values, strict=True))

    with ThreadPoolExecutor(workers) as pool:
        if focus:
            # Only the targeted experiment needs a declaration before reading motion.
            collect(('declaration', source['declaration']) for source in inputs.values())
            for source in inputs.values():
                claim = decoded.get(('declaration', source['declaration']), ())
                source['execution'] = focus(source['execution'], claim)
        collect(job for source in inputs.values() for job in source.items())
    peers = {r['id']:r['duplicateOf'] for r in catalogue if r.get('duplicateOf')}
    report = []
    for key, texts in inputs.items():
        facts = {k:decoded.get((k,t),()) for k,t in texts.items()}
        reasons, matched = compare(facts['execution'],facts['declaration'])
        status = 'REVIEW' if reasons else 'ALIGNED_EVIDENCE' if matched else 'UNRESOLVED'
        record = dict(id=key,status=status,conflicts=reasons,agreements=matched,
                      **{k:[asdict(f) for f in facts[k]] for k in facts})
        if key in peers:
            peer = inputs.get(peers[key],{}).get('execution')
            record['duplicateOf'] = peers[key]
            record['differences'] = compare(facts['execution'],decoded['execution',peer])[0] if peer else None
        report.append(record)
    return report
