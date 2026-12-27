"""Reproduce the original asymmetric retrieval task with official search prefixes."""
from relation_embeddings import OUT, SUITE, corpus,read,save
from wording_similarity import score
from sentence_transformers import SentenceTransformer
import numpy as np
info=read(OUT/'settings.json')
encoder=SentenceTransformer(info['model'],revision=info['revision'],local_files_only=True,device='cuda',model_kwargs={'dtype':'float32'})
library,changed,queries=corpus(SUITE,'abc')
docs=[*library.values(),*changed.values()]
def encode(values,task):
    return encoder.encode(values,prompt_name=task,batch_size=16,normalize_embeddings=True,show_progress_bar=False)
for name,a,b in [('search','Document','SearchQuery'),('similarity','SentenceSimilarity','SentenceSimilarity')]:
    v=np.vstack((encode(docs,a),encode([q[2] for q in queries],b)))
    result=score(library,changed,queries,v)
    save(OUT/('prompt-'+name+'.json'),result)
    print(name,result['embeddingHits'],result['preferredAltered'],result['embeddingTop4'])
