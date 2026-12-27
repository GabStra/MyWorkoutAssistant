"""Evaluate every labelled duplicate in each catalogue without asking for new judgments."""
import json,re,sys
from collections import Counter
from pathlib import Path
import numpy as np
from score_four import references,read,LIB
from exercise_library_generator_pkg.movement_keys import neighbors
from exercise_library_generator_pkg.semantic_neighbors import similarities,shortlist
from wording_similarity import description

out=Path(__file__).parent
models=LIB/'consistency_20261227/models'
items={v['id']:v for vs in read(LIB/'signatures_20261227_VMihSk/new/equipment.json').values() for v in vs}
encoders={}
from sentence_transformers import SentenceTransformer
for name in ['all-MiniLM-L6-v2','bge-base-en-v1.5',*sys.argv[1:]]:
 info=read(models/(name+'.json'))
 encoders[name]=SentenceTransformer(info['model'],revision=info['revision'],local_files_only=True,device='cuda',
                                    model_kwargs={'dtype':'bfloat16'} if name.startswith('Qwen') else {})
result=[]
for g,(rows,labels,pairs,*_) in references():
 ids=[r['id'] for r in rows]
 original=neighbors(rows,items)
 texts=[description(r['planningProfile']['inferred']) for r in rows]
 assert all(texts)
 terms=[set(re.findall(r'\w+',t.casefold())) for t in texts]
 lexical=np.array([[len(x&y)/len(x|y) for x in terms] for y in terms])
 gemma=np.load(models/('gemma-'+g+'.npy'))
 matrices={'words':lexical,'EmbeddingGemma':gemma@gemma.T,'Qwen3-Embedding-0.6B':similarities(texts)}
 for name,model in encoders.items():
  values=model.encode(texts,batch_size=16,normalize_embeddings=False,convert_to_tensor=True,show_progress_bar=False).float().cpu().numpy()
  values/=np.linalg.norm(values,axis=1,keepdims=True)
  matrices[name]=values@values.T
 matrices.update({k+'+words':v+lexical for k,v in matrices.items() if k!='words'})
 def ranks(k,table):
  return {i:sorted((j for j in range(len(rows)) if j!=i),key=lambda j:(-table[i,j],ids[j]))[:4] for i in range(len(rows))}
 peer_lists={k:ranks(k,m) for k,m in matrices.items()}
 live=shortlist(rows)
 assert all([ids[j] for j in v]==live[ids[i]] for i,v in peer_lists['Qwen3-Embedding-0.6B+words'].items())
 for a,b in sorted(pairs):
  i,j=ids.index(a),ids.index(b)
  def rank(x,y,peers):
   return min([peers[u].index(v)+1 for u,v in [(x,y),(y,x)] if v in peers[u]] or [0])
  result.append(dict(group=g, pair=[labels[a]['name'],labels[b]['name']],original=rank(a,b,original),
                     ranks={k:rank(i,j,peers) for k,peers in peer_lists.items()}))
summary={k:dict(first=sum(r['ranks'][k]==1 for r in result),top4=sum(bool(r['ranks'][k]) for r in result),
                union=sum(bool(r['original'] or r['ranks'][k]) for r in result)) for k in matrices}
print(summary)
(out/'ranking.json').write_text(json.dumps(dict(expected=len(result),ordinary=sum(bool(r['original']) for r in result),models=summary,details=result),indent=2)+'\n')
