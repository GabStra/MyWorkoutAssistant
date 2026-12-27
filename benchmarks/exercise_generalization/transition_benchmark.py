"""One cache entry per model, grammar, prompt and isolated input. Offline by default."""
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
import sys
from exercise_library_generator_pkg import transitions as tr
from consistency import ROOT, REFERENCE, read, save, digest, FIELDS
from score_four import references

OUT = ROOT/'transitions_20261227'
OLD = ROOT/'gemma2_20261227'
PRIOR = ROOT/'relations_20261227'
MODEL = 'Qwen3.5-9B-Q6_K'
CACHE = OUT/'cache'
CACHE.mkdir(exist_ok=True,mode=0o700)


def groups():
    for name, path in [('internal',OLD/'internal.json'),('blind',OUT/'blind.json')]:
        yield name, [r[k] for r in read(path) for k in ('valid','invalid')]
    for name,path in [('pairs',PRIOR/'blind_pairs.json'),('triples',OLD/'blind.json')]:
        yield name, [r[k] for r in read(path) for k in ('original','equivalent','foil')]
    for v in ['source',*'abcdef']:
        yield v, read(PRIOR/(v+'.json'))
    for name,(rows,*_) in references():
        yield name,[r['planningProfile']['inferred'] for r in rows]
    changes = read(ROOT/'consistency_20261227/contrasts.json')
    originals = [r for r in read(REFERENCE/'blind.json') if str(r['n']) in changes]
    alterations = []
    for r in originals:
        old,new = changes[str(r['n'])]
        assert sum((r.get(k) or '').count(old) for k in FIELDS)==1
        alterations.append({k:(r.get(k) or '').replace(old,new) for k in FIELDS})
    yield 'contrasts', originals+alterations


def cached(kind,text,port=None):
    key = digest([MODEL,tr.GRAMMAR,tr.PROMPTS[kind],kind,text])
    path = CACHE/key
    if not path.exists() and port:
        raw = tr.request(port,kind,text)
        path.write_text(raw)
    return path.read_text()


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv)>1 else None
    start = monotonic()
    with ThreadPoolExecutor(12) as pool:
        for name,rows in groups():
            jobs = list(dict.fromkeys((k,t) for r in rows for k,t in tr.channels(r).items() if t))
            list(pool.map(lambda pair:tr.parse(cached(*pair,port)),jobs))
            print(name,len(jobs),round(monotonic()-start,1),flush=True)
