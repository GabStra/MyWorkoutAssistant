"""Replay the frozen discovery receipts into the normal pipeline after an interrupted planning pass."""
from pathlib import Path
import json
from unittest.mock import patch
from exercise_library_generator_pkg import generator as g, structured_discovery as sd
from exercise_library_generator_pkg.movement_trace import TraceReader
from workout_generator_pkg.llm_config import build_llm_client,resolve_llm_endpoint

root=Path(__file__).resolve().parent
out=root/'resume'
read=lambda p: json.loads(p.read_text())
baseline=read(root/'checkpoint.coverage.json')
checkpoint=read(root/'checkpoint.json')
gear=read(root.parent/'full_inventory_20261227/equipment.json')
assert all(checkpoint[k]==v for k,v in gear.items())
ep=resolve_llm_endpoint()
assert (ep.base_url,ep.model)==('https://opencode.ai/zen/go/v1','deepseek-v4.1-flash')
scopes={r['scope']:r for r in baseline['inventoryScopes']}
assert len(scopes)==7 and not baseline['generationFailures']
cache=g.InventoryCache(root/'cache',[ep.base_url,ep.model])
report={}
sources={g._candidate_key(r):r for r in checkpoint['sourceExerciseDefinitions']}
assert len(sources)==205
paths={}
make_path=cache.draft_path
lookup=cache.get_draft
def source_path(messages, mode):
    path=make_path(messages,mode)
    if messages[0]=='isolated':
        batch=json.loads(messages[1][-1]['content'].split('Candidates:\n',1)[1])
        candidate=batch[0]['candidate']
        paths[path]=sources[g._candidate_key(candidate)]
    return path
cache.draft_path=source_path
cache.get_draft=lambda path: paths[path] if path in paths else lookup(path)



def restore(equipment,allowed,request,scope,existing,invoke,receipt,**kwargs):
    archive=scopes[receipt['scope']]
    receipt.update(archive)
    rows=[]
    for record in archive.get('renderedPlans',[]):
        candidate=record['candidate']
        assert g._validate_candidate(candidate,gear,allowed,not allowed)==candidate
        rows.append(candidate)
    assert len(existing)+len(rows)==archive['count']
    return rows


def save(snapshot):
    assert snapshot['sourceExerciseDefinitions']==checkpoint['sourceExerciseDefinitions']
    g._save_library_atomic(snapshot,out/'checkpoint.json')


def run():
    resume=out/'checkpoint.json'
    with build_llm_client() as client, patch.object(sd,'discover_scope',restore):
        try:
            library=g.generate_exercise_library(client,gear,structured_discovery=True,max_workers=10,
                coverage_report=report,inventory_cache=cache,audit_passes=0,
                trace_call=TraceReader(client),identity_call=g.json_call_chat_max_with_loading,
                semantic_review_call=g.json_call_chat_max_with_loading,review_checkpoint_callback=save,
                planning_calls=(g.json_call_chat_max_with_loading,g._fast_review),
                resume_planning_from=read(resume) if resume.exists() else checkpoint)
            assert report['selected']==baseline['selected']
            for field in ('generationFailures','semanticDiscards'):
                report[field]=library.pop(field,[])
            g._save_library_atomic(library,out/'library.json')
            print('Published',len(library['exerciseDefinitions']))
        finally:
            g._save_library_atomic(report,out/'library.coverage.json')


if __name__=='__main__':
    run()
