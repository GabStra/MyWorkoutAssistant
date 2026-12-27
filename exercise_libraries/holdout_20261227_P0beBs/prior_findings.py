from blind import read,save,root
rows=read('prior.json')
pairs={r['name']:r for r in read('pair_trace.json')}
notes={
0:'The trace bends the elbows on the pull, but the joint description says they extend. No check binds the written joint direction to that specific phase.',
2:'The model records a free bar and bent elbows. It has no representation of the contact surface needed to wrap the arms around the load.',
5:'The two readers describe the same hand and foot elevation mismatch, yet one labels it identity and the other joint. The category equality check drops it.',
7:'A back pad and elbow flexion are recorded. Shoulder angle relative to the reclined trunk is missing, so the hanging arm is never compared with the stated flexed position.',
9:'The trace records stepping and a worn load. It does not check whether the claimed grip task has a hand-held load. The cues expressly relax the arms.',
10:'The first consistency read identifies the extra shrug. Verification returns no issue. The four-phase trace retains the extra raise and lower, but the only surviving warning is laterality.',
11:'Both readers object to the knee direction. They overlook the explicit conflict between keeping the hips extended and describing hip flexion. The trace lacks per-joint state through lowering.',
12:'The initial readers notice torso contact with the bench. Verification dismisses the concern. The trace records a chest pad and lowering without checking available travel at the start.',
14:'The first trace labels the lower back a brace. The second omits it from both drivers and braces, so the intersection drops the warning even though neither lists it as a driver.',
15:'The initial identity check spots the absent sprint effort. Verification returns no issue. The cycle action has no intensity or interval structure.',
16:'The trace goes from squat to straight-arm plank and back with no press. It assigns chest a driving role and never checks whether the primary triceps tag has a matching loaded phase.',
17:'Both initial readers identify the hold versus rollout mismatch. Both follow-up checks say no issue, leaving only an incomplete profile warning.',
18:'The cue and joint text both place the weight at the chest. The validator questions torso travel without comparing the actual contact site to the named rear placement.'}
for i,r in enumerate(rows):
 if r['category']=='duplicate':
  p=pairs[r['name']]
  if not p['confirmed']:note='Neither direction made the top four. Ranks were '+str(p['rank'])+'.'
  elif p['confirmed']['verdict']=='different':note='The comparison inferred a changed grip from the title despite no such cue.'
  else:note='Confirmation found equivalent instructions. The reverse check vetoed the match based on '+p['difference']['difference']+' without identifying a conflicting cue.'
  r.update(cause='Duplicate matching',note=note,pair=p)
 else:r.update(cause='Review disagreement' if i in (5,10,12,14,15,17) else 'Missing physical comparison',note=notes[i])
assert len(rows)==19 and sum(r['status']=='PASS' for r in rows)==13
save('investigation.json',rows)
text=['# Why 19 diagnoses failed','', 'The review covers 13 missed exercises and six flagged exercises with an unrelated or partial explanation. Each decision was checked against its frozen reasons and original cues. The groups below describe the first actionable failure in each case.','']
for group in ('Duplicate matching','Review disagreement','Missing physical comparison'):
 batch=[r for r in rows if r['cause']==group]
 text.extend([f'## {group} ({len(batch)})',''])
 if group=='Duplicate matching':
  text.extend(['In a replay of the 296 exercises, bypassing only the final difference check while retaining laterality would add 26 candidate links before representative selection. Four match the independently annotated pairs. The other 22 lack a reference match. Require evidence for each claimed difference before deciding.',''])
 for r in batch:
  kind=r.get('assessment',{}).get('match','missed')
  text.extend([f"**{r['name']}** · {kind} · {r['group']} set",'',r['note'],''])
(root/'investigation.md').write_text('\n'.join(text))
