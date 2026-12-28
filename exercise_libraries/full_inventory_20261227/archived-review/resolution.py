"""Blind adjudication. Uses the independent audit inputs and duplicate review only."""
from audit.check import read
from adjudicate import save, decisions
overrides={}
def select(n,verdict,category,reason,peer=None):
    overrides[n]=dict(n=n,verdict=verdict,category=category,reason=reason,duplicateOf=peer)
select(7,'uncertain','identity','The name suggests supination but the instructions do not distinguish this grip from #19.')
select(21,'uncertain','identity','The ring orientation or hand rotation needs clarification to distinguish this from #25.')
select(31,'ok','none','Both feet plantarflex and the rings provide balance only. The app maps both calf regions to calves.')
select(34,'issue','duplicate','Same two-foot heel raise with rings only for balance as #31. The unsupported tag also conflicts with the hand contact.',31)
select(41,'issue','mechanics','The cue puts the rear foot on the bench before taking the loaded bar, while the metadata omits the bench support.')
select(73,'uncertain','identity','Knee position and depth do not establish the distinction from the barbell hinge in #66.')
select(86,'uncertain','mechanics','Clarify pulley offset relative to the arm. The setup gives both side-on and front directions.')
select(115,'ok','none','Seated raise loads the working knee with the foot planted. Both calf regions map to calves.')
select(132,'uncertain','identity','Specify whether the legs and shoulders hover to distinguish the hollow hold from a normal floor press.')
select(145,'uncertain','mechanics','Both feet are planted but the cue raises only one heel. Clarify which foot bears the load.')
select(157,'uncertain','equipment','Confirm the joined straight arms and central weight clear the incline pad at the head end.')
select(158,'uncertain','equipment','Confirm the shared dumbbell can rise toward the torso without striking the bench.')
select(189,'issue','identity','Palms facing the thighs with arms at the sides repeats the neutral grip of #177. A reverse curl requires pronation.',177)
select(194,'ok','none','A load on each knee resists heel elevation. The application maps FRONT_CALVES to the calf group.')
select(203,'uncertain','mechanics','Confirm the elbows start bent. Weights already overhead may leave little room for the first extension.')
select(206,'ok','none','Straddling the bench permits supported forearms and free wrists over the end.')
select(211,'uncertain','mechanics','Overhead arms can have flexed elbows, but the start of the first extension is unspecified.')
select(223,'ok','none','The instructions explicitly lift the hips off the floor before the dip and finish with an extended-elbow hold.')
select(234,'ok','none','Repeated forefoot hops and overhead arm sweeps are consistent with the named action and calf group.')
select(237,'issue','metadata','Only abdominal stabilizers are listed. Repeated active hip flexion is not represented in either muscle list.')
select(255,'ok','none','Both planted feet support the vested heel rise and both listed muscle regions map to calves.')
save('resolution',list(overrides.values()))
