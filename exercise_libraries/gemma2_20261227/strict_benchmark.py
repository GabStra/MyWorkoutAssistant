"""Frozen relation extraction. No expected result, variant, or paired cue enters a prompt."""
from relation_embeddings import OUT, PRIOR, inputs, description, read, save, generate, digest, sys
from strict import collect
from score_four import references


def load(live=False):
    model = read(OUT/'settings.json')['extractor']
    generate.CACHE = OUT/'structured-cache'
    generate.CACHE.mkdir(exist_ok=True,mode=0o700)
    if live:
        if model != generate.resolve_llm_endpoint().model:
            raise ValueError('Extractor changed')
        call = generate.make_call(generate.build_llm_client(max_retries=1), model)
    else:
        def call(messages):
            return (generate.CACHE/digest([model,messages])).read_text()
    texts = inputs(True)
    texts.extend(description(r[k]) for r in read(OUT/'internal.json') for k in ('valid','invalid'))
    texts.extend(description(r['planningProfile']['inferred']) for _,(rows,*_) in references() for r in rows)
    return collect(texts,call,10)


if __name__ == '__main__':
    data = load('--live' in sys.argv)
    print(len(data), 'descriptions, invalid',sum(r is None for r in data.values()))


def evaluate(data):
    from relation_embeddings import triplets, corpus, SUITE
    from exercise_library_generator_pkg.structured_relations import differences, conflicts
    from strict import audit
    from collections import Counter

    lib, changed, queries = corpus(SUITE,'abc')
    suites = dict(previous=list(triplets(PRIOR/'blind_pairs.json')),blind=list(triplets(OUT/'blind.json')),
                  wording=[(v+str(n),None,q,lib[n],changed[n]) for v,n,q in queries])
    scores = read(OUT/'gemma2.json')
    results = {}
    for name,cases in suites.items():
        records = []
        for (key,role,q,t,f),prior in zip(cases,scores['records'][name],strict=True):
            assert key == prior['id']
            def delta(x,y):
                return differences(data[x],data[y]) if data[x] and data[y] else None
            same, foil, direct = delta(q,t), delta(q,f), delta(t,f)
            margin = prior['margins']['whole']
            error = bool(same) if bool(same)!=bool(foil) else margin<=0
            records.append(dict(id=key,relation=role,falseVeto=same,foil=foil,direct=direct,
                                unresolved=any(x is None for x in (same,foil,direct)),error=error))
        results[name] = records
        print(name,{k:sum(bool(r[k]) for r in records) for k in ('falseVeto','foil','direct','unresolved','error')})
    results['internal'] = []
    for row in read(OUT/'internal.json'):
        result = dict(id=row['id'])
        for key in ('valid','invalid'):
            facts = data[description(row[key])]
            result[key] = conflicts(facts) if facts else None
        results['internal'].append(result)
    print('internal',{k:Counter('unknown' if r[k] is None else 'flag' if r[k] else 'clear'
                                  for r in results['internal']) for k in ('valid','invalid')})
    model = read(OUT/'settings.json')['extractor']
    def call(messages):
        return (generate.CACHE/digest([model,messages])).read_text()
    for group,(rows,labels,pairs,*_) in references():
        prior = read(PRIOR/(group+'.json'))
        report = audit(rows,call,6,prior)
        save(OUT/("strict-"+group+'-relations.json'),report)
        assert [r['id'] for r in prior] == [r['id'] for r in report]
        changes = [dict(id=r['id'],verdict=labels[r['id']]['verdict'],reasons=r['conflicts'])
                   for r,p in zip(report,prior) if r['conflicts'] and p['status']=='PASS']
        vetoes = [dict(pair=[a,b],reasons=diff) for a,b in sorted(pairs)
                  if (diff:=differences(data[description(next(r for r in rows if r['id']==a)['planningProfile']['inferred'])] or (),
                                        data[description(next(r for r in rows if r['id']==b)['planningProfile']['inferred'])] or ()))]
        results[group] = dict(changes=changes,vetoes=vetoes)
        print(group,Counter(r['status'] for r in report),Counter(r['verdict'] for r in changes),'known duplicate vetoes',len(vetoes))
    save(OUT/"strict.json",results)


if __name__ == '__main__':
    evaluate(data)
