"""Blind adjudication. Uses the independent audit inputs and duplicate review only."""
from audit.check import read
from adjudicate import save, decisions
overrides={}
def select(n,verdict,category,reason,peer=None):
    overrides[n]=dict(n=n,verdict=verdict,category=category,reason=reason,duplicateOf=peer)
select(10,'uncertain','identity','The name suggests an underhand grip. Neither ring pull establishes grip orientation, so the intended distinction from #12 is unclear.')
select(98,'uncertain','identity','The knee extension tag could distinguish this from #103, but both cues describe a side-held hip hinge from standing and the knee drive is unclear.')
select(103,'uncertain','identity','Hip-width feet and one hand suggest an offset hinge. The reference to a standing leg leaves the stance ambiguous.')
select(109,'issue','metadata','The bench supports the torso, so lower back is not a primary row driver. The central load may also hit the bench.')
select(148,'issue','metadata','The vest loads the hinge but there is no hand load or grip to support the forearm assignment.')
select(21,'issue','identity','The instructions end at a tall deadlift lockout like #24. A clean requires a turnover and catch.',24)
select(160,'issue','duplicate','Facing the bench adds no contact or range stop to the kneeling rollout in #1.',1)
select(167,'issue','duplicate','No bench contact distinguishes this from #166. The descent also incorrectly describes resisting knee flexion.',166)
select(171,'ok','none','The timed plank explicitly links the worn vest. The hold can be timed without tracking a separate weight.')
select(183,'uncertain','equipment','Confirm the hanging bar clears the inclined bench frame and pad throughout the shrug.')
select(190,'issue','metadata','Posterior deltoid alone misrepresents the prime movers in tucked-elbow external rotation. The external rotator cuff is missing.')
select(195,'issue','metadata','Anterior deltoid alone misrepresents tucked-elbow internal rotation, omitting subscapularis and the larger internal rotators.')
select(211,'uncertain','mechanics','Clarify how the arm can hang vertically while remaining braced against the incline pad.')
select(215,'issue','identity','Only the rear foot is elevated as in #116. The stated front-foot elevation lacks a second support.',116)
select(223,'issue','identity','Facing the bench and stepping forward repeats #231. The named lateral approach is missing.',231)
select(231,'issue','metadata','The working foot bears weight on the bench through ascent, inconsistent with floor support. Check the bench rating before use.')
select(241,'issue','mechanics','Starting seated on the pad leaves no room to descend without first moving the hips beyond the edge.')
select(245,'uncertain','identity','The name suggests an underhand grip but the cues do not distinguish it from #150. Confirm grip orientation.')
select(259,'issue','mechanics','The step-down never returns to the hovering start for repeat reps. Bench suitability for loaded stepping is also unverified.')
save('resolution',list(overrides.values()))
