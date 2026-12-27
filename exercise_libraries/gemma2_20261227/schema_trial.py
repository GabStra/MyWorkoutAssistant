from relation_embeddings import *
from exercise_library_generator_pkg.structured_relations import PROMPT, ACTIONS, parse
from strict import collect
import strict as relation_review
from concurrent.futures import ThreadPoolExecutor
relation_review.PROMPT = PROMPT + """
Output only well-formed rows. Before returning, check every column. Use load for any
external implement, body for whole-body posture. Static conditions use phase hold and
mode perform. When a relation does not fit, omit its row entirely. Never use empty strings.
Examples of valid syntax (do not copy facts):
{"facts":[["body","unknown","start","posture","standing","none","perform"],
["elbow","both","effort","joint","extend","none","perform"],
["hand","left","throughout","support","bench","none","perform"],
["load","unknown","start","placement","above","head","perform"]]}"""
model=read(OUT/'settings.json')['extractor']
generate.CACHE=OUT/'trial-cache'
generate.CACHE.mkdir(exist_ok=True,mode=0o700)
texts=[description(r[k]) for r in read(OUT/'internal.json') for k in ('valid','invalid')]
texts.extend(t for _,_,*group in triplets(OUT/'blind.json') for t in group)
def call(messages): return (generate.CACHE/digest([model,messages])).read_text()
data=collect(texts,call,6)
print(len(data),sum(not r for r in data.values()))
