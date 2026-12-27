"""Ablation after the blind run. Compare independently extracted cues and joint claims."""
from relation_embeddings import OUT, read, save, description, generate, digest
from exercise_library_generator_pkg import relation_review as review
from exercise_library_generator_pkg.structured_relations import PROMPT,differences,conflicts
import sys
model=read(OUT/'settings.json')['extractor']
generate.CACHE=OUT/'split-cache'
generate.CACHE.mkdir(exist_ok=True,mode=0o700)
if '--live' in sys.argv:
    if generate.resolve_llm_endpoint().model!=model: raise ValueError('Extractor changed')
    call=generate.make_call(generate.build_llm_client(max_retries=1),model)
else:
    def call(messages): return (generate.CACHE/digest([model,messages])).read_text()
cases=read(OUT/'internal.json')
readings=[]
for mode in ('motion','claim'):
    review.PROMPT = PROMPT + """
Use only facts necessary for the movement. Check that the fourth token names an action
and the fifth token belongs to that action. Use load for implements. Never use hold as a mode.
Split compound statements. Return at most 10 facts. Use start for initial static angles only.
""" + ("""Reconstruct the physical consequences of the setup and execution. Infer necessary
joint changes and contact changes, including release and static constraints, from relative
positions and the described travel. Do not invent a phase that was omitted.""" if mode=='motion' else
"""Read the joint and contact claims literally. Preserve incorrect assertions without correction.""")
    texts=[r[k]['jointAction'] if mode=='claim' else description(dict(r[k],jointAction=None)) for r in cases for k in ('valid','invalid')]
    rejected={}
    values=review.collect(texts,call,6,rejected=rejected)
    readings.append([values[t] for t in texts])
    print(mode,len(values),len(rejected),sum(not v for v in values.values()))
report=[]
for i,(a,b) in enumerate(zip(*readings,strict=True)):
    report.append(dict(id=cases[i//2]['id'],kind=('valid','invalid')[i%2],findings=differences(a,b) if a and b else None))
save(OUT/'split.json',report)
print([(r['id'],r['kind']) for r in report if r['findings']])
