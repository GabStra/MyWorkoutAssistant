from relation_embeddings import extract, description, sys
from score_four import references
texts = list(dict.fromkeys(description(r['planningProfile']['inferred'])
                           for _, (rows,*_) in references() for r in rows))
print(len(extract(texts,'--live' in sys.argv)),flush=True)
