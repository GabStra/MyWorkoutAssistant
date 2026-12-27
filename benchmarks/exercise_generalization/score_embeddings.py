"""Compare frozen cue retrieval, paired physical changes and catalogue neighbors."""
import re
import sys
import numpy as np
from relation_embeddings import OUT, PRIOR, SUITE, ROLES, read, save, extract, corpus, description, triplets
from score_four import references
from exercise_library_generator_pkg.movement_keys import neighbors


def matrices(texts, readings, vectors):
    def cosine(values):
        matrix = np.stack([vectors[t] for t in values])
        return matrix @ matrix.T

    whole = cosine(texts)
    parts = []
    for role in ROLES:
        values = [readings[t][role] for t in texts]
        present = np.array([v is not None for v in values])
        # A missing statement supplies no evidence for or against the match.
        parts.append(np.where(np.outer(present, present), cosine([v or t for v, t in zip(values, texts)]), whole))
    roles = np.mean(parts, axis=0)
    words = [set(re.findall(r'\w+', t.casefold())) for t in texts]
    overlap = np.array([[len(x & y) / len(x | y) for y in words] for x in words])
    return dict(whole=whole, relations=roles, combined=(whole + roles)/2, hybrid=whole+overlap)


def paired(groups, tables, indices):
    return [dict(id=key, relation=role, margins={k:float(m[indices[q],indices[t]]-m[indices[q],indices[f]])
            for k,m in tables.items()}) for key,role,q,t,f in groups]


def evaluate(encode, historical=True):
    lib, changed, queries = corpus(SUITE, 'abc')
    suites = dict(previous=list(triplets(PRIOR/'blind_pairs.json')), blind=list(triplets(OUT/'blind.json')))
    suites['wording'] = [(v+str(n), None, q, lib[n], changed[n]) for v,n,q in queries]
    texts = list(dict.fromkeys([*lib.values(), *(t for group in suites.values() for _,_,*ts in group for t in ts)]))
    history = list(references()) if historical else []
    historical_texts = [[description(r['planningProfile']['inferred']) for r in rows] for _,(rows,*_) in history]
    readings = extract(list(dict.fromkeys(texts + sum(historical_texts, []))))
    distinct = list(dict.fromkeys([*readings, *(v for row in readings.values() for v in row.values() if v)]))
    array = np.asarray(encode(distinct),dtype=np.float32)
    norms = np.linalg.norm(array,axis=1,keepdims=True)
    if len(array) != len(distinct) or not np.isfinite(norms).all() or (norms == 0).any():
        raise ValueError('Invalid embeddings')
    vectors = dict(zip(distinct, array/norms, strict=True))
    indices = {t:i for i,t in enumerate(texts)}
    tables = matrices(texts, readings, vectors)
    results = {k:paired(group,tables,indices) for k,group in suites.items()}
    for record, (_,n,q) in zip(results['wording'], queries, strict=True):
        record['hits'] = {k:bool(np.argmax(m[indices[q],:len(lib)]) == list(lib).index(n)) for k,m in tables.items()}
    items = {v['id']:v for vs in read(SUITE.parent/'signatures_20261227_VMihSk/new/equipment.json').values() for v in vs}
    ranks = []
    for (group,(rows,_,pairs,*_)), cues in zip(history,historical_texts,strict=True):
        ids = [r['id'] for r in rows]
        peers = neighbors(rows,items)
        sims = matrices(cues,readings,vectors)
        for a,b in sorted(pairs):
            def rank(m, left, right):
                i,j = ids.index(left),ids.index(right)
                return sorted((k for k in range(len(rows)) if k!=i),key=lambda k:(-m[i,k],ids[k])).index(j)+1
            ranks.append(dict(group=group, pair=[a,b], original=b in peers[a] or a in peers[b],
                              ranks={k:min(rank(m,a,b),rank(m,b,a)) for k,m in sims.items()}))
    summary = {}
    for k in tables:
        summary[k] = dict(hits=sum(r['hits'][k] for r in results['wording']),
                          errors={s:sum(r['margins'][k]<=0 for r in rs) for s,rs in results.items()})
        if ranks:
            summary[k].update(first=sum(r['ranks'][k]==1 for r in ranks),top4=sum(r['ranks'][k]<=4 for r in ranks),
                              union=sum(r['original'] or r['ranks'][k]<=4 for r in ranks))
    print(summary,flush=True)
    return dict(summary=summary,records=results,ranks=ranks)


if __name__ == '__main__':
    from sentence_transformers import SentenceTransformer
    name = sys.argv[1] if len(sys.argv)>1 else 'gemma2'
    info = read(OUT/'settings.json' if name=='gemma2' else SUITE/'models'/(name+'.json'))
    kwargs = {'dtype':'bfloat16'} if name.startswith('Qwen') else {'dtype':'float32'}
    model = SentenceTransformer(info['model'],revision=info['revision'],local_files_only=True,
                                device='cuda',model_kwargs=kwargs)
    def encode(texts):
        prompt = 'SentenceSimilarity' if name=='gemma2' else None
        return model.encode(texts,prompt_name=prompt,batch_size=24,convert_to_tensor=True,
                            show_progress_bar=False).float().cpu().numpy()
    save(OUT/(name+'.json'),evaluate(encode,historical=name=='gemma2'))
