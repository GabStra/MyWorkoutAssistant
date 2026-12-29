"""Periodic smooth motion fit: cyclic cubic B-splines of bounded joint angles fitted to the saved evidence.

One generator for every movement. Inputs are a ``FitInput`` (see ``evidence.py``); nothing is read from disk.

Where sources disagree, the earlier one wins: what the approved definition states, then what the pictures show, then
anatomy and physics, then assumptions about what is unseen (smoothness, angle priors, grips, holds). An assumption's
weight is set so that it fills gaps and removes noise; it does not move a limb or a support away from where it is seen."""
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import scipy.sparse as sp
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.spatial.transform import Rotation as Rot

from ..contacts import holding_rows, runs_cyclic, sole_pitch
from ..fit.canonical import STEP_CLEAR_M, swing_arc
from ..physics.body import body_masks
from ..mannequin import BODY_KG, contact_height
from ..physics.clearance import drawn_body, floor_heights
from ..physics.grip_selection import select_grip
from ..physics.hold import cup_hands
from ..render.rig_extras import frame_extras
from ..source.refine import bend_visibility
from ..validate.policy import RANGE_PRESERVED_RATIO
from ..validate.intent import bearing_joints
from . import align
from .depth import body_lateral, depth_priors, unseen
from .rig import DOFS, HI, I, LO, NAMES, ND, SH_CONE, SL, Rig, frame_of
from .scene import DEFAULT_LOAD_KG

DSIG, DMOVE = .08, .012  # metres: the steady sideways offset may be off by DSIG, its change over time by DMOVE


@dataclass(frozen=True)
class FitInput:
    """What one accepted candidate gives the fit. World: the pipeline fit frame, metres, +y up."""
    candidate: Any            # clip (contract declarations) and pose (execution, contacts, equipment)
    target: np.ndarray        # (T,24,3) rebuilt source joints
    current: np.ndarray       # (T,24,3) kinematic fit: bone lengths and support heights
    floor: float
    times: np.ndarray
    u: np.ndarray             # (T,24,2) detected 2D joints
    w: np.ndarray             # (T,24) their confidence
    camera: np.ndarray        # 3x3, fit frame -> camera
    image_transform: tuple    # scale/rotation/offset of the source-to-image registration
    spine_uv: np.ndarray      # (T,3,2) seen hip, mid spine, neck
    spine_w: np.ndarray       # (T,)
    contacts: tuple           # (joint, surface, start, end) of the kinematic fit
    handles: tuple            # names of the held handles
    equipment: tuple
    hold: bool
    held_elbow: float | None = None  # radians the elbows hold where hands cup a weight (hidden_wrists)


KNOT_S=.25; STILL_MPS=.05; STILL_S=.5; STILL_M=.04
PLANTED_M=.002          # how closely a standing foot keeps the place it was planted at
SPREAD_M=.01            # how closely a resting left and right support stay as far apart as seen: angle priors are guesses
S2D, S3D_SEEN, S3D_UNSEEN, SJERK = .03, (.10,.10,.25), (.05,.05,.15), 40.0
# smoothness is an assumption: SJERK only takes out noise; the angles' third difference is scaled with it (ANGLE_JERK)
ANGLE_JERK = 2.5
# both smoothness penalties (position jerk, SJERK, and the angles' third difference) are widened together, stepwise,
# while they flatten observed elbow/knee bend: either one alone still holds a turnaround back
JERK_WIDENING, BEND_MOVING, RANGE_SLACK = (1, 2, 4, 10), np.radians(25), .05
HIDDEN_FOREARM, WHOLE_FOREARM = .7, .9   # share of its length a forearm looks: wrist ignored .. trusted (hidden_wrists)
ELBOWS_HELD=np.radians(45.)   # cupping hands whose elbows are seen to bend less than this hold them at one bend
SHINGE=np.radians(10.)     # elbow and knee bend of the reconstruction: depth-independent evidence of range of motion
def basis(T,K):
    B=np.zeros((T,K))
    for t in range(T):
        u=t*K/T; j=int(u); f=u-j
        for k,w in enumerate(((1-f)**3/6,(3*f**3-6*f*f+4)/6,(-3*f**3+3*f*f+3*f+1)/6,f**3/6)): B[t,(j+k-1)%K]+=w
    return B
GROUPS=[('trunk',['root_pos','root_rot','spine1','spine2','spine3','neck'],None,['pelvis','spine3','head'])]
for n in ('left','right'):
    GROUPS.append((n+'_arm',[n+x for x in ('_collar','_shoulder','_shoulder_twist','_elbow','_wrist')],n+'_shoulder',[n+x for x in ('_elbow','_wrist','_hand')]))
    GROUPS.append((n+'_leg',[n+x for x in ('_hip','_knee','_ankle')],n+'_hip',[n+x for x in ('_knee','_ankle','_foot')]))
# right = SIGN * left for a mirrored body (x axis of the rig is lateral)
SIGN=dict(_collar=(-1,-1),_shoulder=(-1,1),_shoulder_twist=(-1,),_elbow=(1,),_wrist=(1,-1),_hip=(1,-1,-1),_knee=(1,),_ankle=(1,-1))
def mirrors(execution):
    """limb dofs the definition declares mirrored; a sagittal torso mirrors the shoulder girdle too"""
    parts=[]
    if execution.torso=='sagittal' or execution.arms=='mirrored': parts.append('_collar')
    if execution.arms=='mirrored': parts+=['_shoulder','_shoulder_twist','_elbow','_wrist']
    if execution.legs=='mirrored': parts+=['_hip','_knee','_ankle']
    return parts
def legs_idle(regions, execution, target, spans_feet):
    """Plant idle legs symmetrically unless the source shows a staggered stance or the legs take part."""
    if not regions:
        # Older clips lack a moving-region declaration. Require a still lower body
        # as well as two planted feet before treating the uneven depth as camera error.
        legs = [I(f'{side}_{joint}') for side in ('left', 'right') for joint in ('hip', 'knee', 'ankle')]
        if np.ptp(target[:, legs], axis=0).max() > STILL_M:
            return False
    ahead=target[:,I('left_ankle')]-target[:,I('right_ankle')]
    x=body_lateral(target,NAMES)
    ahead=ahead-(ahead*x).sum(1)[:,None]*x
    return (not set(regions)&{'lower_limb','hips','knees','ankles','feet'} and execution.legs!='alternating'
            and execution.stance in ('stationary_bilateral','unconstrained') and spans_feet
            and float(np.median(np.linalg.norm(ahead,axis=1)))<.25)
def ties(J,fps,K,hold):
    """control index per (knot, dof); equal index = same value, so a still stretch is exactly still."""
    T=len(J); lab=np.tile(np.arange(K)[:,None],(1,ND)); report={}
    for name,dofs,anchor,watch in GROUPS:
        cols=np.concatenate([np.arange(ND)[SL[d]] for d in dofs])
        if hold: lab[:,cols]=0; report[name]=1.0; continue
        P=J[:,[I(w) for w in watch]]
        if anchor:
            Rp=frame_of(J[:,I('left_hip')]-J[:,I('right_hip')],J[:,I('spine1')]-J[:,I('pelvis')])
            P=np.einsum('tji,tkj->tki',Rp,P-J[:,[I(anchor)]])
        P=gaussian_filter1d(P,3,axis=0,mode='wrap')
        speed=np.linalg.norm((np.roll(P,-1,0)-np.roll(P,1,0))*fps/2,axis=-1).max(1)
        parent=np.arange(K); held=0
        def find(i):
            while parent[i]!=i: i=parent[i]
            return i
        segments=[]
        for run in runs_cyclic(speed<STILL_MPS):
            # slow is not still: cut where the run has crept more than STILL_M, and leave a gap so two places stay two
            start=0
            for i in range(1,len(run)+1):
                if i<=start: continue
                if i==len(run) or np.ptp(P[run[start:i+1]],axis=0).max()>STILL_M:
                    if i-start>=STILL_S*fps: segments.append(run[start:i])
                    start=i if i-start<STILL_S*fps else i+int(2*T/K)
                    if start>=len(run): break
        for run in segments:
            trim=int(round(T/K))        # leave the turn into and out of a hold its own timing
            if len(run)-2*trim<max(3,STILL_S*fps/2): continue
            run=run[trim:-trim]; held+=len(run)
            ks=sorted({(int(t*K/T)+o)%K for t in run for o in (-1,0,1,2)})
            for k in ks[1:]: parent[find(k)]=find(ks[0])
        root=np.array([find(i) for i in range(K)])
        lab[:,cols]=root[:,None]; report[name]=held/T
    return lab,report
def standing_on_both(J,both_down):
    """(T,) 0..1: both feet down and both legs straight, the stance a step leaves and comes back to."""
    straight=[]
    for side in ('left','right'):
        u=J[:,I(side+'_hip')]-J[:,I(side+'_knee')]; v=J[:,I(side+'_ankle')]-J[:,I(side+'_knee')]
        angle=np.degrees(np.arccos(np.clip((u*v).sum(1)/np.linalg.norm(u,axis=1)/np.linalg.norm(v,axis=1),-1,1)))
        straight.append(np.clip((angle-140)/20,0,1))
    return both_down*np.minimum(*straight)


def level_evidence(inp: FitInput) -> FitInput:
    """``inp`` with the reconstruction and its camera rolled together so a sagittal trunk is level.

    A movement declared sagittal has its shoulders and hips level, and every later stage holds them so. A steady tilt
    of the rebuilt left-right is therefore the estimated world's, not the body's: it is taken out of the world itself,
    camera included, so the images read as before. Taken out of the body alone, the limbs had to bend and reach to
    stay where the detections are."""
    if inp.candidate.pose.execution.torso != 'sagittal':
        return inp
    across = np.median(body_lateral(inp.target, NAMES), 0)
    across = across / np.linalg.norm(across)
    if abs(across[1]) >= .5:         # not a roll: this left-right is not meant to be horizontal
        return inp
    flat = across * [1., 0., 1.]
    axis = np.cross(across, flat / np.linalg.norm(flat))
    size = np.linalg.norm(axis)
    if size < 1e-6:
        return inp
    turn = Rot.from_rotvec(axis / size * np.arcsin(min(size, 1.))).as_matrix()
    about = np.median(inp.target[:, I('pelvis')], 0)
    return replace(inp, target=(inp.target - about) @ turn.T + about, camera=inp.camera @ turn.T)


def seen_elbow_bend(inp):
    """(T,) radians: how far the elbows are bent in the pictures, the arms moving as one. An arm counts where it is
    detected and neither of its bones is mostly along the camera ray; both are averaged, gaps filled round the loop."""
    T=len(inp.target)
    if inp.held_elbow is not None: return np.full(T,inp.held_elbow)
    scale=float(np.hypot(*inp.image_transform[:2])); bent=np.full((T,2),np.nan)
    fps=(T-1)/(inp.times[-1]-inp.times[0])
    for k,side in enumerate(('left','right')):
        j=[I(f'{side}_{n}') for n in ('shoulder','elbow','wrist')]
        u=inp.u[:,j[0]]-inp.u[:,j[1]]; v=inp.u[:,j[2]]-inp.u[:,j[1]]
        lu,lv=np.linalg.norm(u,axis=1),np.linalg.norm(v,axis=1)
        bones=[np.median(np.linalg.norm(inp.current[:,I(a)]-inp.current[:,I(b)],axis=1))*scale for a,b in
               ((f'{side}_shoulder',f'{side}_elbow'),(f'{side}_elbow',f'{side}_wrist'))]
        seen=(inp.w[:,j].min(1)>.5)&(lu>.4*bones[0])&(lv>.4*bones[1])
        cosine=(u*v).sum(1)/np.maximum(lu*lv,1e-9)
        bent[seen,k]=np.pi-np.arccos(np.clip(cosine[seen],-1,1))
    rows=np.nonzero(np.isfinite(bent).any(1))[0]
    if not len(rows): return np.zeros(T)
    filled=np.interp(np.arange(T),rows,np.nanmean(bent[rows],axis=1),period=T)
    return gaussian_filter1d(median_filter(filled,max(3,int(round(fps*.3))|1),mode='wrap'),fps*.1,mode='wrap')


def hidden_wrists(inp: FitInput) -> FitInput:
    """``inp`` without the wrists a cupped weight hides. There the detector places a wrist part way down the forearm,
    which reads as an elbow bent towards the camera: the more a forearm looks shorter than it is, the less its wrist
    counts. Only where both hands cup one head of a weight; elsewhere a short forearm points along the camera ray.

    Elbows that are not the movement there (a pullover, unlike a triceps extension) also hold the one bend the
    pictures show on average: a hidden wrist leaves it unsaid, and arms locked straight on one weight have no give."""
    if not getattr(inp.candidate.pose, 'hands_apart', None):
        return inp
    scale = float(np.hypot(*inp.image_transform[:2]))
    w = inp.w.copy()
    for side in ('left', 'right'):
        elbow, wrist = I(f'{side}_elbow'), I(f'{side}_wrist')
        bone = np.median(np.linalg.norm(inp.current[:, elbow] - inp.current[:, wrist], axis=1)) * scale
        looks = np.linalg.norm(inp.u[:, wrist] - inp.u[:, elbow], axis=1) / max(bone, 1e-9)
        seen = np.clip((looks - HIDDEN_FOREARM) / (WHOLE_FOREARM - HIDDEN_FOREARM), 0., 1.)
        w[:, [wrist, I(f'{side}_hand')]] *= seen[:, None]
    bend = seen_elbow_bend(inp)  # from every wrist: the hidden ones are only wrong where they are hidden
    held = float(np.median(bend)) if np.ptp(bend) < ELBOWS_HELD else None
    return replace(inp, w=w, held_elbow=held)


class Fit:
    def __init__(s,inp,turn=0.,jerk=SJERK,even=False):
        s.jerk=jerk; s.inp=inp; s.even=even      # elbows keep about one bend
        s.turn=turn
        s.target=inp.target; s.current=inp.current; s.floor=float(inp.floor); T=s.T=len(s.target)
        s.fps=(T-1)/(inp.times[-1]-inp.times[0]); period=T/s.fps; s.hold=bool(inp.hold)
        s.K=8 if s.hold else max(8,int(round(period/KNOT_S)))
        # world frame: turn about gravity only, camera turned with it (the image is unchanged)
        s.R,s.yaw_deg,s.yaw_from=align.yaw_to_axis(s.target)
        s.R=Rot.from_euler('y',turn,degrees=True).as_matrix()@s.R; s.yaw_deg+=turn
        s.target=s.target@s.R.T; s.current=s.current@s.R.T; s.pull={}
        s.apart=getattr(inp.candidate.pose,'hands_apart',None)
        if apart:=s.apart:     # one head cupped: the footage shows the arms together, not as rebuilt
            s.target=cup_hands(s.target,NAMES,apart,seen_elbow_bend(inp))
        s.rig=Rig(s.target,s.current); s.A0=s.rig.ik(s.target)
        s.sel=inp.candidate
        if s.sel.clip.held_limbs: s.K+=s.K%2
        s.eq=list(inp.equipment)
        s.B=basis(T,s.K)
        lab,s.stillness=ties(s.target,s.fps,s.K,s.hold)
        ex=s.sel.pose.execution
        down={}
        for j,_,a,b in inp.contacts: down[j]=down.get(j,0)+b+1-a
        planted = all(max(down.get(n+'_foot', 0), down.get(n+'_ankle', 0)) >= .9*T for n in ('left', 'right'))
        s.idle = not s.sel.pose.stepping and legs_idle(s.sel.clip.moving_regions, ex, s.target, planted)
        legs=['_hip','_knee','_ankle'] if s.idle else []
        if s.idle:
            for n in ('left','right'): lab[:,np.concatenate([np.arange(ND)[SL[n+p]] for p in legs])]=0
        dof_of=np.tile(np.arange(ND),(s.K,1)); sign=np.ones((s.K,ND))
        for part in mirrors(ex)+[p for p in legs if p not in mirrors(ex)]:
            L,R_=SL['left'+part],SL['right'+part]
            both=np.minimum(lab[:,L],lab[:,R_])      # one side still and the other not cannot both be kept: they are one variable
            lab[:,L]=both; lab[:,R_]=both
            dof_of[:,R_]=np.arange(ND)[L]; sign[:,R_]=np.array(SIGN[part])
        key=lab*ND+dof_of
        kinds={x.split('_')[1] for x in s.sel.clip.held_limbs}
        if kinds:                      # second repetition = first, mirrored and half a period later
            parts=(['_hip','_knee','_ankle'] if 'leg' in kinds else [])+(['_shoulder','_shoulder_twist','_elbow','_wrist'] if 'arm' in kinds or ex.arms=='mirrored' else [])
            # the second half has no footage of its own: limbs declared mirrored repeat too
            h=s.K//2; rep={}; flip={}
            def find(a):
                g=1.
                while a in rep: g*=flip[a]; a=rep[a]
                return a,g
            for part in parts:
                for one,two in (('left','right'),('right','left')):
                    for k in range(s.K):
                        for o,(x,y) in enumerate(zip(range(ND)[SL[one+part]],range(ND)[SL[two+part]])):
                            a,ga=find(int(key[k,x])); b,gb=find(int(key[(k+h)%s.K,y]))
                            if a!=b: rep[b]=a; flip[b]=ga*gb*SIGN[part][o]*sign[k,x]*sign[(k+h)%s.K,y]
            for k in range(s.K):
                for q in range(ND):
                    a,g=find(int(key[k,q])); key[k,q]=a; sign[k,q]*=g
        uniq,inv=np.unique(key.ravel(),return_inverse=True)
        s.nz=len(uniq); s.dof=uniq%ND
        s.Mt=sp.csr_matrix((sign.ravel(),(np.arange(s.K*ND),inv)),(s.K*ND,s.nz)); s.lab=lab; s.inv=inv.reshape(s.K,ND)
        lo_,hi_=LO.copy(),HI.copy()
        if ex.torso=='sagittal':             # no side bend or twist anywhere along the trunk
            for k in (1,2,3): lo_[SL[f'spine{k}']][1:]=0; hi_[SL[f'spine{k}']][1:]=0
        s.lo=lo_[s.dof]; s.hi=hi_[s.dof]
        s.BI=sp.kron(sp.csr_matrix(s.B),sp.identity(ND),format='csr')@s.Mt          # z -> per-frame angles
        # camera
        M=inp.camera@s.R.T; sc,ss,mx,my,ix,iy=inp.image_transform; R2=np.array([[sc,-ss],[ss,sc]]); s.scale=float(np.hypot(sc,ss))
        flip=np.array([[1,0,0],[0,-1,0]])
        s.Pim=R2@flip@M; off=np.array([ix,iy])-R2@np.array([mx,my]); u=inp.u; w=inp.w
        prox=[I(n) for n in ('left_hip','right_hip','left_shoulder','right_shoulder')]
        res=(s.target@s.Pim.T+off-u)[:,prox][w[:,prox]>.3]; off=off-np.median(res,0)
        s.off=off; s.u=u; s.w=np.where(w>.2,w,0); s.M=M
        # supports: bearing and declared contacts stay put
        c=s.sel
        bear=bearing_joints(NAMES,holding_rows(c.clip.contacts,c.pose.raised_feet),c.pose.observed_contact,s.target,c.pose.stepping)
        spans={}
        for j,surface,a,b in inp.contacts: spans.setdefault(j,np.zeros(T,bool))[a:b+1]=True
        for j in bear: spans.setdefault(j,np.zeros(T,bool))[:]=True
        s.spans={I(j):m_ for j,m_ in spans.items() if j in NAMES}
        # one place per support; a stepping foot has one per stretch it stands
        moved={I(f"{j.removesuffix('_foot')}_{p}") for j in c.pose.stepping for p in ('foot','ankle')}
        s.anchors=[(j,part) for j,m_ in s.spans.items() for part in (stands(m_) if j in moved else (m_,))]
        s.bear=bear
        # a foot that stands on nothing: its keypoint is too coarse to turn or point it, so the ankle stays at rest
        s.free_feet=[n for n in ('left','right') if not {I(n+'_foot'),I(n+'_ankle')}&set(s.spans)]
        for n in s.free_feet:
            at=np.isin(s.dof,np.arange(ND)[SL[n+'_ankle']]); s.lo[at]=0; s.hi[at]=0
            s.w[:,I(n+'_foot')]=0
        s.rest_on=body_masks(c.pose.observed_contact,T)
        s.heights={n:contact_height(s.target,NAMES,n) for n in s.rest_on}
        s.soles=[(n,sole_pitch(n)) for n in ('left','right') if I(n+'_foot') in s.spans
                 and (s.spans[I(n+'_foot')].all() or I(n+'_foot') in moved)]
        # floor clearance per joint and frame, raised from the drawn body after each solve
        s.radius=np.full((T,24),.01); s.keep_clear=None
        for n in ('left','right'):     # a foot between two places it stands passes over the floor, never drags
            foot=I(n+'_foot')
            if foot in moved and foot in s.spans: s.radius[:,foot]+=STEP_CLEAR_M*swing_arc(s.spans[foot])
        s.dist=[]   # (joint a, joint b, length): rigid grips
        med=lambda a,b: float(np.median(np.linalg.norm(s.current[:,I(a)]-s.current[:,I(b)],axis=1)))
        if 'BARBELL' in s.eq or ('DUMBBELL' in s.eq and 'both' in [str(h) for h in inp.handles]):
            # one weight in both hands holds them as far apart as the kinematic fit held it; a bar, as the input has them
            held=s.current if 'BARBELL' not in s.eq else s.target
            apart=float(np.median(np.linalg.norm(held[:,I('left_wrist')]-held[:,I('right_wrist')],axis=1)))
            s.dist.append(('left_wrist','right_wrist',s.apart or apart))     # cupped: as seen
        s.level=False; s.on_back=False; s.bar_share=0.    # carried bar mass per body mass, for the balance
        if 'BARBELL' in s.eq:
            s.level=True
            if s.sel.pose.bar_position=='upper_back':
                s.on_back=True      # the hands keep their place in the chest's own frame
                # the mass the simulation gives the bar (scene.py): counted as the body's own, it throws the hips far
                # back to balance a hinge and straightens the knees the pictures show bent
                s.bar_share=(s.sel.clip.load_kg or DEFAULT_LOAD_KG)/BODY_KG
    def angles(s,z): return (s.BI@z[:s.nz]).reshape(s.T,ND)
    def jac_fk(s,A,P):
        J=np.zeros((s.T,72,ND)); h=1e-5
        for k in range(ND):
            A2=A.copy(); A2[:,k]+=h; J[:,:,k]=((s.rig.fk(A2)-P)/h).reshape(s.T,72)
        J[np.abs(J)<1e-7]=0
        return sp.block_diag([sp.csr_matrix(J[t]) for t in range(s.T)],format='csr')
    def build(s):
        """constant linear operators on flattened joints (T*72)"""
        T=s.T; n=T*72; ix=np.arange(n).reshape(T,24,3); ops=[]; rhs=[]
        def lin(rows,cols,vals,b): 
            ops.append(sp.csr_matrix((vals,(rows,cols)),(len(b),n))); rhs.append(b)
        for limb in s.sel.clip.held_limbs:
            side,kind=limb.split('_')
            s.w[:,[I(f'{side}_{x}') for x in (('knee','ankle','foot') if kind=='leg' else ('elbow','wrist','hand'))]]=0
        t,j=np.nonzero(s.w); k=len(t); Pm=s.Pim/s.scale*(1/S2D)
        rows=np.repeat(np.arange(2*k),3); cols=np.repeat(ix[t,j],2,axis=0).ravel()
        vals=(Pm[None]*np.sqrt(s.w[t,j])[:,None,None]).ravel()
        b=((s.u[t,j]-s.off)/s.scale/S2D*np.sqrt(s.w[t,j])[:,None]).ravel(); lin(rows,cols,vals,b)
        sig=np.where((s.w>0)[:,:,None],np.array(S3D_SEEN),np.array(S3D_UNSEEN))
        sig[:,[I('spine1'),I('spine2'),I('spine3')]]=.4        # no detector sees the spine; its reconstructed curve is not evidence
        sig[:,[I(n+'_foot') for n in s.free_feet]]=10.
        # a hand no detector sees has no position of its own: the reconstructed one only bends the wrist
        for sd in ('left','right'): sig[s.w[:,I(sd+'_hand')]==0,I(sd+'_hand')]=10.
        W=(s.M[None,None]/sig[...,None])                      # T,24,3,3
        rows=np.repeat(np.arange(n),3); cols=np.repeat(ix.reshape(-1,3),3,axis=0).ravel()
        lin(rows,cols,W.reshape(-1),np.einsum('tjab,tjb->tja',W,s.target).ravel())
        # jerk, cyclic
        jw=s.fps**3/s.jerk*np.sqrt(30/s.fps)
        rows=[];cols=[];vals=[]
        for o,c in ((2,1),(1,-3),(0,3),(-1,-1)):
            rows.append(np.arange(n)); cols.append(np.roll(ix,-o,0).ravel()); vals.append(np.full(n,c*jw))
        lin(np.concatenate(rows),np.concatenate(cols),np.concatenate(vals),np.zeros(n))
        s.L=sp.vstack(ops).tocsr(); s.b=np.concatenate(rhs)
        # angle priors: stay near the analytic decomposition (settles twists the joints cannot see), low third difference
        A0=np.clip(s.A0,LO,HI); C0=np.linalg.lstsq(s.B,A0,rcond=None)[0]
        ang=np.ones(ND); ang[SL['root_pos']]=0
        W0=sp.diags(np.tile(ang/.6/np.sqrt(4),s.K))@s.Mt
        D3=np.zeros((s.K,s.K))
        for i in range(s.K):
            for o,c in ((2,1),(1,-3),(0,3),(-1,-1)): D3[i,(i+o)%s.K]+=c
        W3=sp.kron(sp.csr_matrix(D3),sp.diags(ang/(ANGLE_JERK*s.jerk/SJERK)))@s.Mt       # widened with the jerk penalty (fit_motion)
        s.Az=sp.vstack([W0,W3]).tocsr(); s.bz=np.concatenate([np.tile(ang/.6/np.sqrt(4),s.K)*C0.ravel(),np.zeros(s.K*ND)])
        # hinge bend per frame, from the reconstruction
        cols=np.concatenate([np.arange(ND)[SL[n+j]] for n in ('left','right') for j in ('_elbow','_knee')])
        rows=(np.arange(T)[:,None]*ND+cols).ravel()
        Sel=sp.csr_matrix((np.full(len(rows),1/SHINGE),(np.arange(len(rows)),rows)),(len(rows),T*ND))
        Ah=Sel@s.BI
        hb=gaussian_filter1d(A0[:,cols],1,axis=0,mode='wrap').ravel()/SHINGE
        # elbows and knees bend in the sagittal plane: where the camera sees that plane, the images say how much
        trust=1.05-np.median(unseen(s.target,NAMES,s.M[2]))
        s.Az=sp.vstack([s.Az,Ah*trust]).tocsr(); s.bz=np.concatenate([s.bz,hb*trust])
        if s.even:      # each elbow stays softly about its own mean bend; where the images show a change, they still win
            C=sp.csr_matrix(np.eye(s.K)-1./s.K)
            for side in ('left','right'):
                at=np.arange(s.K)*ND+SL[side+'_elbow'].start
                s.Az=sp.vstack([s.Az,C@s.Mt[at]/np.radians(2.)]).tocsr(); s.bz=np.concatenate([s.bz,np.zeros(s.K)])
        sig=np.full(ND,np.inf)
        for side in ('left','right'):
            sig[SL[side+'_collar']]=np.radians(3)
            sig[SL[side+'_hip'].start+1:SL[side+'_hip'].stop]=np.radians(5)
        for k in (1,2,3): sig[SL[f'spine{k}']][1:]=np.radians(3)
        if s.sel.pose.execution.torso=='sagittal': sig[SL['root_rot']]=np.radians(4)
        if standing(s): sig[SL['root_rot'].start]=np.inf      # trunk pitch follows the images and balance, not the reconstruction
        neutral={k:LO[SL[f'spine{k}'].start]+np.radians(25) for k in (1,2,3)}     # the rest curve of the body model
        for k in (1,2,3): sig[SL[f'spine{k}'].start]=np.radians(4)
        # an unseen wrist keeps to its reconstructed angle: nothing else says where it is, unless the hand carries the body
        loose=[sd for sd in ('left','right') if not s.w[:,I(sd+'_hand')].any() and not {I(sd+'_hand'),I(sd+'_wrist')}&set(s.spans)]
        for sd in loose: sig[SL[sd+'_wrist']]=np.radians(5)
        cols=np.nonzero(np.isfinite(sig))[0]; rows=(np.arange(T)[:,None]*ND+cols).ravel(); wv=np.tile(1/sig[cols]/np.sqrt(4),T)
        Sel=sp.csr_matrix((wv,(np.arange(len(rows)),rows)),(len(rows),T*ND))
        ref=gaussian_filter1d(s.A0[:,cols],3,axis=0,mode='wrap')       # the shoulders included: they shrug and retract
        for k in (1,2,3): ref[:,cols==SL[f'spine{k}'].start]=neutral[k]
        share=float(np.median(unseen(s.target,NAMES,s.M[2])))
        # a limb the images show straight is straight: believed in full once the camera is 45 deg round from a view along
        # its bending plane's edge (a real bend shows at .7 of its size or more); nearer that view a folded limb can look
        # straight, and the belief stays as small as the share seen
        visible=min(1.,max(share,4*share-1))
        s.straight={}       # (side, limb end) -> per frame, how far the images show that limb straight
        # hands on one cupped head: the elbows keep the bend the pictures show, soft where the arms only look straight
        soft=seen_elbow_bend(s.inp) if s.apart else None
        # one free weight in both hands, a palm under each head. Hands cupping one head do not send the elbows out,
        # so there a straight arm in the picture is read as for any other
        cradle=(not s.level and not s.apart
                and ('left_wrist','right_wrist') in {(a,b) for a,b,_ in s.dist})
        for joint,a_,c_,part in (('_elbow','_shoulder','_wrist','arms'),('_knee','_hip','_ankle','legs')):
            # hands brought together on one weight send the elbows out: that bend is in no sagittal plane, so a side
            # view shows a straight line where the arm is bent
            if cradle and part=='arms':
                for n in ('left','right'): s.straight[n,'wrist']=np.zeros(T)
                continue
            mirrored=getattr(s.sel.pose.execution,part)=='mirrored'
            seen={}; in_view={}; bent={}
            for n in ('left','right'):
                u_=s.u[:,I(n+a_)]-s.u[:,I(n+joint)]; v_=s.u[:,I(n+c_)]-s.u[:,I(n+joint)]
                deg=np.degrees(np.arccos(np.clip((u_*v_).sum(1)/np.maximum(np.linalg.norm(u_,axis=1)*np.linalg.norm(v_,axis=1),1e-9),-1,1)))
                trust=np.min([s.w[:,I(n+x)] for x in (a_,joint,c_)],axis=0)
                seen[n]=np.clip((deg-150)/20,0,1)*trust*visible
                if mirrored:
                    lengths=(s.rig.len[I(n+joint)],s.rig.len[I(n+c_)])
                    in_view[n]=bend_visibility(u_,v_,lengths,s.scale,trust)
                    bent[n]=deg<150
            if mirrored:
                # A forearm or shin pointing into the camera can look straight at full bend.
                # A better view of the opposite limb can contradict that reading.
                for side,other in (('left','right'),('right','left')):
                    conflict=bent[other] & (in_view[other]>0) & (in_view[side]==0)
                    seen[side]=np.where(conflict,0.,seen[side])
                seen={n:np.maximum(seen['left'],seen['right']) for n in seen}
            for n in ('left','right'):
                s.straight[n,'wrist' if part=='arms' else 'ankle']=seen[n]
                rows_=np.nonzero(seen[n]>0)[0]
                if not len(rows_): continue
                Sel_=sp.csr_matrix((seen[n][rows_]/np.radians(4),(np.arange(len(rows_)),rows_*ND+SL[n+joint].start)),(len(rows_),T*ND))
                kept=soft[rows_]*seen[n][rows_]/np.radians(4) if soft is not None and part=='arms' else np.zeros(len(rows_))
                s.Az=sp.vstack([s.Az,Sel_@s.BI]).tocsr(); s.bz=np.concatenate([s.bz,kept])
        s.spine=spine_evidence(s)
        flex=[SL[f'spine{k}'].start for k in (1,2,3)]                  # neutral only as far as the curve is not seen
        hold_=np.where(np.isin(cols,flex)[None,:],1-.75*s.spine[0][:,None],1.).ravel()
        Sel=sp.diags(hold_)@Sel; wv=wv*hold_
        s.Az=sp.vstack([s.Az,Sel@s.BI]).tocsr(); s.bz=np.concatenate([s.bz,ref.ravel()*wv])
        z=np.linalg.lstsq((s.Mt.T@s.Mt).toarray(),s.Mt.T@C0.ravel(),rcond=None)[0]
        s.place0=np.array([np.median(s.target[m_,j],0) for j,m_ in s.anchors]).reshape(-1)
        p0=s.place0.reshape(-1,3); s.py=np.full(len(p0),.05); s.px=np.full(len(p0),.05)
        for i,(j,m_) in enumerate(s.anchors):
            # height of a support is the grounding stage's (native shoe and body geometry), not the raw target's
            foot=NAMES[j].split('_')[-1] in ('foot','ankle')
            p0[i,1]=np.median(s.current[m_,j,1]); s.py[i]=.002 if foot else .01
            if foot and s.sel.pose.stepping:   # where a stepping movement stands is the video's word; the raw target drifts
                p0[i,[0,2]]=planted_at(s.current,s.target,j,m_); s.px[i]=PLANTED_M
        x_=np.median(body_lateral(s.target,NAMES),0)*[1,0,1]; x_/=np.linalg.norm(x_); mid_=np.median(s.target[:,I('pelvis')]@x_)
        keys=[j if m_.all() else None for j,m_ in s.anchors]
        for part,end in (('legs','foot'),('legs','ankle'),('arms','wrist'),('arms','hand')):
            a_,b_=I('left_'+end),I('right_'+end)
            if (getattr(s.sel.pose.execution,part)!='mirrored' and not (part=='legs' and s.idle)) or a_ not in s.spans or b_ not in s.spans: continue
            if not (s.spans[a_].all() and s.spans[b_].all()): continue
            i_,j_=keys.index(a_),keys.index(b_)
            half=(p0[i_]@x_-p0[j_]@x_)/2
            if part=='legs': half=stance(s,half*2)/2
            rest=(p0[i_]-(p0[i_]@x_)*x_+p0[j_]-(p0[j_]@x_)*x_)/2
            p0[i_]=rest+(mid_+half)*x_; p0[j_]=rest+(mid_-half)*x_
        feet=[I('left_foot'),I('right_foot')]
        s.centre=x_ if (s.sel.pose.execution.legs=='mirrored' or s.idle) and all(j in s.spans and s.spans[j].all() for j in feet) else None
        s.place0=p0.reshape(-1)
        rests={NAMES[j]:i for i,(j,m_) in enumerate(s.anchors) if m_.mean()>=.85 and not s.sel.pose.stepping}
        s.pairs=[(i,rests['right'+n[4:]]) for n,i in rests.items() if n.startswith('left_') and 'right'+n[4:] in rests]
        held={NAMES[j] for j,m_ in s.spans.items() if m_.all()}
        grip={(a,b):d for a,b,d in s.dist}.get(('left_wrist','right_wrist'))
        if s.level or grip is not None: held|={'left_wrist','right_wrist'}        # an implement holds the hands
        s.plumbed=set()     # wrists whose free weight is held plumb over the shoulder somewhere in the loop
        s.depth=depth_priors(s.target,NAMES,s.M[2],held,None if s.level else grip,
                             {end for part,end in (('arms','wrist'),('legs','ankle')) if getattr(s.sel.pose.execution,part)=='mirrored'})
        # a sagittal trunk is level and faces along the world, when its left-right is horizontal at all
        a_=np.median(body_lateral(s.target,NAMES),0)
        s.square=None
        s.lateral_step = bool(s.sel.pose.stepping and s.sel.clip.lateral_step)
        if (s.sel.pose.execution.torso=='sagittal' or s.lateral_step) and abs(a_[1])<.5:
            s.square=np.eye(3)[0 if abs(a_[0])>abs(a_[2]) else 2]
        return s.project(np.concatenate([z,s.place0,[float(np.mean(t_)) for _,_,t_ in s.depth[2]],[0.]]))
    def project(s,z):
        z=z.copy(); z[:s.nz]=np.clip(z[:s.nz],s.lo,s.hi)
        for n in ('left','right'):
            a=s.inv[:,SL[n+'_shoulder']]
            v=z[a]; r=np.linalg.norm(v,axis=1); f=np.minimum(1,np.radians(SH_CONE)/np.maximum(r,1e-9))
            z[a]=v*f[:,None]
        return z
    def residual(s,z,jac=False):
        A=s.angles(z); P=s.rig.fk(A); p=P.reshape(-1); T=s.T; places=z[s.nz:s.nz+3*len(s.anchors)].reshape(-1,3)
        r=[s.L@p-s.b, s.Az@z[:s.nz]-s.bz]
        npl=len(z)-s.nz; offsets=z[s.nz+places.size:]       # one steady sideways offset per limb bone
        if jac:
            Jp=s.jac_fk(A,P)@s.BI
            J=[sp.hstack([s.L@Jp,sp.csr_matrix((s.L.shape[0],npl))]), sp.hstack([s.Az,sp.csr_matrix((s.Az.shape[0],npl))])]
        def add(res,rows,cols,vals,pr=None,pc=None,pv=None):
            r.append(res)
            if jac:
                G=sp.csr_matrix((vals,(rows,cols)),(len(res),T*72))
                H=sp.csr_matrix((pv,(pr,pc)),(len(res),npl)) if pr is not None else sp.csr_matrix((len(res),npl))
                J.append(sp.hstack([G@Jp,H]))
        ix=np.arange(T*72).reshape(T,24,3)
        for i,(j,m_) in enumerate(s.anchors):
            k=int(m_.sum()); rows=np.arange(3*k); w=1/.004
            add(((P[m_,j]-places[i])*w).ravel(),rows,ix[m_,j].ravel(),np.full(3*k,w),rows,np.tile(np.arange(3)+3*i,k),np.full(3*k,-w))
            # height, and a foot's place, count as much as all the frames that hold it
            flat=s.px[i] if s.px[i]<.05 else .05*np.sqrt(k)
            w3=np.sqrt(k)/np.array([flat,s.py[i],flat])
            add((places[i]-s.place0[3*i:3*i+3])*w3,[],[],[],np.arange(3),np.arange(3)+3*i,w3)
        for i,j in s.pairs:     # where the pair is may follow the pictures; how it is spread stays as seen
            w3=np.sqrt(min(s.anchors[i][1].sum(),s.anchors[j][1].sum()))/SPREAD_M
            flat_=np.array([w3,0,w3])
            add(((places[i]-places[j])-(s.place0[3*i:3*i+3]-s.place0[3*j:3*j+3]))*flat_,[],[],[],
                np.tile(np.arange(3),2),np.concatenate([np.arange(3)+3*i,np.arange(3)+3*j]),np.concatenate([flat_,-flat_]))
        def numeric(Q,qi,fn):
            res=fn(Q); G=np.zeros((T,)+Q.shape[1:])
            if jac:
                for k in range(Q.shape[1]):
                    for c in range(3):
                        Q2=Q.copy(); Q2[:,k,c]+=1e-6; G[:,k,c]=(fn(Q2)-res)/1e-6
            add(res,np.repeat(np.arange(T),Q.shape[1]*3),qi.ravel(),G.ravel())
        # floor hinge
        if s.keep_clear is not None:
            n_,least=s.keep_clear; mid=(P[:,I('left_wrist')]+P[:,I('right_wrist')])/2
            short=least-(mid*n_).sum(1); t_=np.nonzero(short>0)[0]
            add(short[t_]/.004,np.repeat(np.arange(len(t_)),6),np.concatenate([ix[t_,I('left_wrist')],ix[t_,I('right_wrist')]],1).ravel(),
                np.tile(-n_[t_],(1,2)).ravel()*.5/.004)
        need=s.floor+s.radius-P[:,:,1]; t,j=np.nonzero(need>0)
        add(need[t,j]/.002,np.arange(len(t)),ix[t,j,1],np.full(len(t),-1/.002))
        for n,mask in s.rest_on.items():
            j=I(n); k=int(mask.sum())
            add((P[mask,j,1]-s.floor-s.heights[n])/.005,np.arange(k),ix[mask,j,1],np.full(k,200.))
        for n,pitch in s.soles:
            a,fo=I(n+'_ankle'),I(n+'_foot'); L=s.rig.len[fo]
            down=s.spans[fo]
            add((P[down,fo,1]-P[down,a,1]-L*np.sin(pitch))/.004,np.repeat(np.arange(down.sum()),2),
                np.stack([ix[down,fo,1],ix[down,a,1]],1).ravel(),np.tile([250.,-250.],down.sum()))
            # knee stays over the toes of a planted sole (same rule as fit.canonical)
            idx=[I(n+'_hip'),I(n+'_knee'),a,fo]
            def aside(Q):
                axis_=Q[:,2]-Q[:,0]; toes=(Q[:,3]-Q[:,2])*[1,0,1]; nr=np.cross(axis_,toes)
                upright=axis_[:,1]<-.5*np.linalg.norm(axis_,axis=1)
                return upright*((Q[:,1]-Q[:,0])*nr).sum(1)/np.maximum(np.linalg.norm(nr,axis=1),1e-6)/.015
            numeric(P[:,idx],ix[:,idx],aside)
        # project rule: the trunk may not fold further than 145 deg unless the reference itself does
        for upper in (['neck'],['left_shoulder','right_shoulder']):
            idx=[I('left_hip'),I('right_hip'),I('spine1')]+[I(u) for u in upper]
            def angle(Q):
                a=Q[:,:2].mean(1)-Q[:,2]; b=Q[:,3:].mean(1)-Q[:,2]
                return np.degrees(np.arccos(np.clip((a*b).sum(1)/np.linalg.norm(a,axis=1)/np.linalg.norm(b,axis=1),-1,1)))
            floor_=np.minimum(145.,angle(s.target[:,idx])-1)
            numeric(P[:,idx],ix[:,idx],lambda Q: np.maximum(floor_+1-angle(Q),0)/2.)
        if s.centre is not None:            # mirrored legs on both feet: the pelvis is between them
            v=s.centre; ids=[I('pelvis'),I('left_foot'),I('right_foot')]
            add((P[:,ids[0]]-(P[:,ids[1]]+P[:,ids[2]])/2)@v/.01,np.repeat(np.arange(T),9),ix[:,ids].ravel(),
                np.tile(np.concatenate([v,-v/2,-v/2])/.01,T))
        if s.centre is not None and s.sel.pose.execution.torso=='sagittal':     # and the trunk stands straight above it
            v=s.centre; ids=[I('pelvis'),I('left_shoulder'),I('right_shoulder')]
            add(((P[:,ids[1]]+P[:,ids[2]])/2-P[:,ids[0]])@v/.01,np.repeat(np.arange(T),9),ix[:,ids].ravel(),
                np.tile(np.concatenate([-v,v/2,v/2])/.01,T))
        if standing(s):
            use=sorted({I(n) for a,b,_ in MASS for n in (a,b)}|{I(n) for n in ('left_wrist','right_wrist','left_shoulder','right_shoulder','left_hip','right_hip')})
            at={j:i for i,j in enumerate(use)}
            load=s.bar_share                                # a bar on the back counts towards the balance
            def mid(Q,a,b): return (Q[:,at[I(a)]]+Q[:,at[I(b)]])/2
            # over the feet it stands on: a foot in the air is no support
            down=np.stack([s.spans[I(n+'_foot')] for n in ('left','right')],1).astype(float)
            down[down.sum(1)==0]=1
            if s.sel.pose.stepping:    # a wide stance: the foot the weight is over carries it
                v=body_lateral(s.target,NAMES).mean(0); v/=np.linalg.norm(v)
                left,right=((s.target[:,I(n+'_ankle')]+s.target[:,I(n+'_foot')])@v/2 for n in ('left','right'))
                weight_at=sum(w_*(s.target[:,I(a)]+s.target[:,I(b)])@v/2 for a,b,w_ in MASS)/sum(w_ for _,_,w_ in MASS)
                over=np.clip((weight_at-left)/np.where(np.abs(right-left)>.05,right-left,np.inf)+np.where(np.abs(right-left)>.05,0,.5),0,1)
                down*=np.stack([1-over,over],1)+1e-3
            down/=down.sum(1,keepdims=True)
            def base(Q): return down[:,:1]*mid(Q,'left_ankle','left_foot')+down[:,1:]*mid(Q,'right_ankle','right_foot')
            def com(Q):
                c=sum(w_*mid(Q,a,b) for a,b,w_ in MASS)/sum(w_ for _,_,w_ in MASS)
                return (c+load*mid(Q,'left_wrist','right_wrist'))/(1+load)
            def straight(a,b,c):
                u=s.target[:,I(a)]-s.target[:,I(b)]; v=s.target[:,I(c)]-s.target[:,I(b)]
                ang=np.degrees(np.arccos(np.clip((u*v).sum(1)/np.linalg.norm(u,axis=1)/np.linalg.norm(v,axis=1),-1,1)))
                return np.clip((ang-140)/20,0,1)
            upright=np.minimum(straight('left_hip','left_knee','left_ankle'),straight('left_shoulder','left_hip','left_knee'))
            axes=np.eye(3)[[0,2]]
            if s.sel.pose.stepping:   # a step carries the weight sideways, where the camera saw it: only fore-aft is balanced
                v=np.cross([0,1.,0],body_lateral(s.target,NAMES).mean(0)); axes=(v/np.linalg.norm(v))[None]
            for e in axes:
                numeric(P[:,use],ix[:,use],lambda Q,e=e: (com(Q)-base(Q))@e/(.03/(1+2*load)))
                for a,b in (('left_shoulder','right_shoulder'),('left_hip','right_hip')):
                    numeric(P[:,use],ix[:,use],lambda Q,e=e,a=a,b=b: upright*((mid(Q,a,b)-base(Q))@e)/.04)
        if s.on_back:
            def chest(Q):   # Q: left collar, right collar, neck, spine3, wrist
                F=frame_of(Q[:,1]-Q[:,0],Q[:,2]-Q[:,3]); return np.einsum('tji,tj->ti',F,Q[:,4]-Q[:,3])
            for side in ('left','right'):
                idx=[I(n) for n in ('left_collar','right_collar','neck','spine3',side+'_wrist')]
                local=np.median(chest(s.current[:,idx]),0)
                for c in range(3): numeric(P[:,idx],ix[:,idx],lambda Q,c=c: (chest(Q)[:,c]-local[c])/.01)
        # a declared mirrored pair keeps the reconstruction's spread: sideways is mostly what one camera cannot see
        for part,end in (('arms','wrist'),('legs','ankle')):
            if getattr(s.sel.pose.execution,part)!='mirrored': continue
            a,b=I('left_'+end),I('right_'+end)
            x=s.target[:,I('left_hip')]-s.target[:,I('right_hip')]+s.target[:,I('left_shoulder')]-s.target[:,I('right_shoulder')]
            x=x/np.linalg.norm(x,axis=1)[:,None]
            seen=1-s.depth[1]*(1-s.depth[3][end])   # the reconstructed spread counts only where the camera sees sideways
            res=(((P[:,a]-P[:,b])-(s.target[:,a]-s.target[:,b]))*x).sum(1)*seen/.04
            v=x*(seen/.04)[:,None]
            if s.even and end=='wrist':      # here the arms' opening is the open question: only their nearest approach is kept
                # believed where the images show the arms at their longest: there nothing is left for them to open into
                long=sum(np.linalg.norm(s.u[:,I(n+'_wrist')]-s.u[:,I(n+'_shoulder')],axis=1)*(s.w[:,I(n+'_wrist')]>0) for n in ('left','right'))
                near=long>=np.percentile(long,75)
                res=res*near; v=v*near[:,None]
            add(res,np.repeat(np.arange(T),6),np.concatenate([ix[:,a],ix[:,b]],1).ravel(),np.concatenate([v,-v],1).ravel())
        x,weight,terms,_=s.depth; amp=np.sqrt(weight)    # |lateral . camera ray|
        rows=np.arange(T)
        for k,(j,parent,target) in enumerate(terms):
            if s.even and NAMES[j].endswith('wrist'): continue
            # a straight limb points one way: its two bones cannot each hold a sideways offset of their own (the offsets
            # hands measured on one cupped head give them lie on one line, so those still hold)
            side,joint=NAMES[j].split('_')
            one_way=joint in ('elbow','wrist') and s.apart
            held_=amp*(1 if one_way else np.sqrt(1-s.straight[side,'wrist' if joint in ('elbow','wrist') else 'ankle']))*np.ones(T)
            dev=((P[:,j]-P[:,parent])*x).sum(1)
            cols=np.concatenate([ix[:,j],ix[:,parent]],1).ravel(); rr=np.repeat(rows,6)
            # motion along the ray needs evidence; the steady part is held loosely to the simplest value
            v=x*(held_/DMOVE)[:,None]
            add((dev-(target-np.mean(target))-offsets[k])*held_/DMOVE,rr,cols,np.concatenate([v,-v],1).ravel(),
                rows,np.full(T,3*len(s.anchors)+k),-held_/DMOVE)
            v=x*(held_/DSIG)[:,None]
            add((dev-target)*held_/DSIG,rr,cols,np.concatenate([v,-v],1).ravel())
        if s.square is not None:
            if s.lateral_step:
                # The two ankles share depth throughout the step, including the swing.
                # Hip flexion and knee travel in the sagittal plane remain free.
                v = np.cross(s.square, [0, 1., 0])
                a, b = I('left_ankle'), I('right_ankle')
                add((P[:,a]-P[:,b])@v/.002, np.repeat(np.arange(T),6), np.concatenate([ix[:,a],ix[:,b]],1).ravel(),
                    np.tile(np.concatenate([v,-v])/.002,T))
            for n in ('shoulder','hip'):
                a,b=I('left_'+n),I('right_'+n)
                for v in (np.array([0,1.,0]),np.cross(s.square,[0,1.,0])):
                    add((P[:,a]-P[:,b])@v/.005,np.repeat(np.arange(T),6),np.concatenate([ix[:,a],ix[:,b]],1).ravel(),
                        np.tile(np.concatenate([v,-v])/.005,T))
        if s.sel.pose.stepping:   # standing on both feet, the body keeps its place between them: smoothing the steps
            # either side of it would otherwise carry the stride into the stance
            v=body_lateral(s.target,NAMES).mean(0); v/=np.linalg.norm(v)
            stand=standing_on_both(s.target,s.spans[I('left_foot')]&s.spans[I('right_foot')])
            t_=np.nonzero(stand>0)[0]; g=np.sqrt(stand[t_])/.005
            ids=[I('pelvis'),I('left_ankle'),I('right_ankle')]
            for w_ in (np.array([1,-.5,-.5]),np.array([0,1,-1])):     # pelvis between the ankles, ankles apart
                off_=np.einsum('k,tkc,c->t',w_,(P[:,ids]-s.target[:,ids])[t_],v)
                add(off_*g,np.repeat(np.arange(len(t_)),9),ix[t_][:,ids].ravel(),
                    ((w_[:,None]*v).ravel()[None]*g[:,None]).ravel())
        if s.idle:
            v=body_lateral(s.target,NAMES).mean(0); v/=np.linalg.norm(v)
            sep=lambda n: float(np.median((s.target[:,I('left_'+n)]-s.target[:,I('right_'+n)])@v))
            hip,knee,ankle=sep('hip'),sep('knee'),stance(s,sep('ankle'))
            for n in ('left','right'):
                h,k,a=(I(f'{n}_{x}') for x in ('hip','knee','ankle'))
                u=knee_place(hip,knee,ankle,s.rig.len[k]/(s.rig.len[k]+s.rig.len[a]))
                add((P[:,k]-P[:,h]-u*(P[:,a]-P[:,h]))@v/.01,np.repeat(np.arange(T),9),np.concatenate([ix[:,h],ix[:,k],ix[:,a]],1).ravel(),
                    np.tile(np.concatenate([(u-1)*v,v,-u*v])/.01,T))
        if s.idle:          # feet as wide apart as the reconstruction has them
            v=body_lateral(s.target,NAMES).mean(0); v/=np.linalg.norm(v)
            W=stance(s,float(np.median((s.target[:,I('left_ankle')]-s.target[:,I('right_ankle')])@v)))
            a,b=I('left_ankle'),I('right_ankle')
            add(((P[:,a]-P[:,b])@v-W)/.01,np.repeat(np.arange(T),6),np.concatenate([ix[:,a],ix[:,b]],1).ravel(),
                np.tile(np.concatenate([v,-v])/.01,T))
        # a free weight that the video shows about plumb over its shoulder (lockout, a hanging arm, the path of a
        # press) sits exactly there, where it takes no effort: along the body's facing only, sideways stays what it is
        if {'DUMBBELL','DUMBBELLS','BARBELL'}&set(s.eq) and 'CABLE' not in s.eq:
            h=np.cross([0,1.,0],body_lateral(s.target,NAMES).mean(0)); h/=np.linalg.norm(h)
            for n in ('left','right'):
                a,b=I(n+'_shoulder'),I(n+'_wrist')
                v=s.target[:,b]-s.target[:,a]
                lean=np.degrees(np.arctan2(np.abs(v@h),np.abs(v[:,1])))
                w_=np.clip((14-lean)/6,0,1)*np.clip((np.abs(v[:,1])-.15)/.1,0,1)
                t_=np.nonzero(w_>0)[0]
                if not len(t_): continue
                s.plumbed.add(NAMES[b])
                g=np.sqrt(w_[t_])/.015
                add((P[t_,b]-P[t_,a])@h*g,np.repeat(np.arange(len(t_)),6),np.concatenate([ix[t_,b],ix[t_,a]],1).ravel(),
                    (np.concatenate([h,-h])[None]*g[:,None]).ravel())
        trust,seen=s.spine
        if trust.max()>0:
            idx=[I('pelvis'),I('spine2'),I('neck')]
            def model(Q): return bow(Q@s.Pim.T,0,1,2)/s.scale
            Q=P[:,idx]; base=model(Q); w_=np.sqrt(trust)/.01; G=np.zeros((T,3,3))
            if jac:
                for k in range(3):
                    for c in range(3):
                        Q2=Q.copy(); Q2[:,k,c]+=1e-6; G[:,k,c]=(model(Q2)-base)/1e-6
            add((base-seen-z[-1])*w_,np.repeat(np.arange(T),9),ix[:,idx].ravel(),(G*w_[:,None,None]).ravel(),
                np.arange(T),np.full(T,npl-1),-w_)
        for a,b,d in s.dist:
            v=P[:,I(a)]-P[:,I(b)]; n=np.linalg.norm(v,axis=1); u=v/n[:,None]/.01
            add((n-d)/.01,np.repeat(np.arange(T),6),np.concatenate([ix[:,I(a)],ix[:,I(b)]],1).ravel(),np.concatenate([u,-u],1).ravel())
        if s.level:
            a,b=I('left_wrist'),I('right_wrist')
            add((P[:,a,1]-P[:,b,1])/.02,np.repeat(np.arange(T),2),np.stack([ix[:,a,1],ix[:,b,1]],1).ravel(),np.tile([50.,-50.],T))
        for j,Q in s.pull.items():          # aligned path: shape about its centre, position left free
            C=np.eye(T)-1./T; res=(C@(P[:,j]-Q)).ravel()/.02
            add(res,np.repeat(np.arange(3*T),T),np.tile(ix[:,j].T,(T,1)).ravel(),(np.repeat(C,3,axis=0)/.02).ravel())
        r=np.concatenate(r)
        return (r,sp.vstack(J).tocsr()) if jac else r
    def solve(s,z,iters=40,tol=2e-4):
        lam=1e-2; r=s.residual(z); cost=r@r
        for it in range(iters):
            r,J=s.residual(z,True); g=J.T@r; H=(J.T@J).toarray()
            done=False
            while not done:
                free=np.ones(len(z),bool); n=s.nz
                free[:n]=~(((z[:n]<=s.lo+1e-9)&(g[:n]>0))|((z[:n]>=s.hi-1e-9)&(g[:n]<0))|(s.lo==s.hi))
                D=np.diag(H)+1e-2
                step=np.zeros(len(z)); step[free]=-np.linalg.solve(H[np.ix_(free,free)]+lam*np.diag(D[free]),g[free])
                z2=s.project(z+step); r2=s.residual(z2); c2=r2@r2
                if c2<cost: done=True
                else:
                    lam*=8
                    if lam>1e7: return z,it,cost
            gain=(cost-c2)/cost; z,cost=z2,c2; lam=max(lam/4,1e-4)
            if gain<tol: break
        return z,it+1,cost
# segment masses (Dempster): joint pairs whose midpoint carries the share
MASS=[('head','head',.08),('pelvis','neck',.50)]+[(f'{n}_{a}',f'{n}_{b}',m_) for n in ('left','right')
      for a,b,m_ in (('hip','knee',.10),('knee','ankle',.047),('ankle','foot',.014),('shoulder','elbow',.028),('elbow','wrist',.022))]
def lateral(J):
    """body left-right axis per frame, from the hip and shoulder lines"""
    x=J[:,I('left_hip')]-J[:,I('right_hip')]+J[:,I('left_shoulder')]-J[:,I('right_shoulder')]
    return x/np.linalg.norm(x,axis=1)[:,None]
def bow(P2,a,m,b):
    """signed offset of m from the chord a->b in the picture"""
    c=P2[:,b]-P2[:,a]; o=P2[:,m]-P2[:,a]
    return (c[:,0]*o[:,1]-c[:,1]*o[:,0])/np.maximum(np.linalg.norm(c,axis=1),1e-9)
def spine_evidence(s):
    """seen change of the spine's curve: (trust per frame, metres of bow). A vertebral point is not the model's joint,
    so only the change counts; where the trunk points at the camera the chord says nothing."""
    xy=s.inp.spine_uv
    if not s.inp.spine_w.any(): return np.zeros(s.T),np.zeros(s.T)
    seen=bow(xy,0,1,2)/s.scale
    chord=np.linalg.norm(xy[:,2]-xy[:,0],axis=1)/s.scale
    trunk=np.median(np.linalg.norm(s.current[:,I('neck')]-s.current[:,I('pelvis')],axis=1))
    return s.inp.spine_w*np.clip((chord/trunk-.5)/.3,0,1),seen


def planted_at(current,target,j,mask):
    """Horizontal place of a foot that stands during ``mask``: where the grounded fit (``current``) planted it, moved
    by the steady offset between the fit's pelvis and the target's. The target is the rebuilt source before planting,
    whose feet drift with the reconstruction's root."""
    root=I('pelvis')
    return np.median(current[mask,j][:,[0,2]],0)-np.median(current[:,root][:,[0,2]]-target[:,root][:,[0,2]],0)


def stance(s,seen):
    """feet as wide apart as the reconstruction has them. Only a stance narrower than the hips needs the camera to see it
    sideways: along the ray it is no evidence, and feet cannot be squeezed together on it."""
    hips=float(np.median(np.linalg.norm(s.target[:,I('left_hip')]-s.target[:,I('right_hip')],axis=1)))
    if abs(seen)>=hips: return seen
    u=min(1.,2*float(np.median(unseen(s.target,NAMES,s.M[2]))))
    return (1-u)*seen+u*float(np.copysign(hips,seen))
def knee_place(hip,knee,ankle,straight):
    """how far from hip to ankle, sideways, an idle leg has its knee, from the sideways widths the reconstruction shows.
    Between the straight leg's line (``straight``, the thigh's share of the leg) and 1, the knee over the foot."""
    spread=ankle-hip
    if abs(spread)<.02: return straight
    return float(np.clip((knee-hip)/spread,straight,1.))
def stands(mask):
    """one mask per unbroken stretch of ``mask``"""
    edges=np.flatnonzero(np.diff(np.r_[False,mask,False].astype(int)))
    out=[]
    for a,b in zip(edges[::2],edges[1::2]):
        out.append(np.zeros(len(mask),bool)); out[-1][a:b]=True
    return out
def standing(s):
    """on its feet and on nothing else, from the supports and the reconstruction only"""
    if len(s.soles)!=2 or any(NAMES[j].split('_')[-1] not in ('foot','ankle') for j in s.spans): return False
    mid=lambda n: (s.target[:,I('left_'+n)]+s.target[:,I('right_'+n)])/2
    lean=((mid('shoulder')+mid('hip'))/2-(mid('ankle')+mid('foot'))/2)[:,[0,2]]
    if np.median(np.linalg.norm(lean,axis=1))>.25: return False      # held up by something else (rings, a seat)
    y=lambda n: np.median(s.target[:,I(n),1])
    return y('pelvis')-y('left_ankle')>.5*(s.rig.len[I('left_knee')]+s.rig.len[I('left_ankle')])
def drawn_heights(J,floor):
    body=drawn_body(J,NAMES,frame_extras(J,tuple(NAMES)),True)
    return {k:np.broadcast_to(np.asarray(v,float),(len(J),)) for k,v in floor_heights(body,floor).items()}
def part_joints(part):
    if part=='torso': return ['pelvis','spine1','spine2','spine3','neck','left_shoulder','right_shoulder']
    if part=='hips': return ['pelvis','left_hip','right_hip']
    if part in ('head','neck'): return [part]
    side=part.split('_')[0]; p=part[len(side)+1:]
    j={'thigh':['hip','knee'],'knee':['knee'],'hip':['hip'],'shin':['knee','ankle'],'ankle':['ankle'],'foot':['ankle','foot'],
       'upper_arm':['shoulder','elbow'],'shoulder':['shoulder'],'elbow':['elbow'],'forearm':['elbow','wrist'],'wrist':['wrist'],'hand':['wrist','hand']}.get(p)
    return [f'{side}_{x}' for x in j] if j else []
LIMB=dict(left_arm=['left_elbow','left_wrist'],right_arm=['right_elbow','right_wrist'],left_leg=['left_knee','left_ankle'],right_leg=['right_knee','right_ankle'],trunk=['left_hip','right_hip','left_shoulder','right_shoulder','neck','head'])
def bend_kept(joints, seen) -> dict:
    """Share of each moving elbow's / knee's observed bend range that ``joints`` keeps."""
    def bend(P, chain):
        a, b, c = (P[:, I(n)] for n in chain)
        u, v = b - a, c - b
        return np.arccos(np.clip((u * v).sum(1) / np.maximum(np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1), 1e-9), -1, 1))
    out = {}
    for side in ('left', 'right'):
        for name, ends in (('elbow', ('shoulder', 'elbow', 'wrist')), ('knee', ('hip', 'knee', 'ankle'))):
            chain = [f'{side}_{n}' for n in ends]
            was = np.ptp(bend(seen, chain))
            if was >= BEND_MOVING:
                out[f'{side}_{name}'] = float(np.ptp(bend(joints, chain)) / was)
    return out


def fit_motion(inp: FitInput) -> dict:
    """The smooth motion for one candidate, in a world frame turned about gravity (``world_rotation``).

    A moving elbow or knee that keeps less than the project's share of its observed bend range, and gets it back with
    the widest smoothness penalties, lost it to them: the narrowest penalty that gives (nearly) all of it back wins.
    Other losses are not the penalty's and only reported (``bend_range_kept``)."""
    def fit(factor):
        made = _fit(inp, SJERK * factor)
        kept = bend_kept(made['joints'] @ made['world_rotation'], inp.target)
        made['info'].update(jerk_widening=factor, bend_range_kept={k: round(v, 2) for k, v in kept.items()})
        return made, kept

    made, kept = fit(1)
    short = {k for k, v in kept.items() if v < RANGE_PRESERVED_RATIO}
    if not short:
        return made
    widest, kept = fit(JERK_WIDENING[-1])
    wanted = {k: min(kept[k], 1.0) - RANGE_SLACK for k in short if kept[k] >= RANGE_PRESERVED_RATIO}
    if not wanted:
        return made
    for factor in JERK_WIDENING[1:-1]:
        trial, kept = fit(factor)
        if all(kept[k] >= v for k, v in wanted.items()):
            return trial
    return widest


def _fit(inp: FitInput, jerk: float) -> dict:
    f=Fit(inp,0.,jerk); z=f.build(); z,it,c=f.solve(z); rounds=[]
    if f.yaw_from.startswith('upright'):      # square the fitted body to the world, not the reconstruction's twisted hips
        P_=f.rig.fk(f.angles(z))
        v=np.median(sum(P_[:,I('left_'+n)]-P_[:,I('right_'+n)] for n in ('hip','shoulder','foot')),0)
        a=np.degrees(np.arctan2(v[0],v[2])); turn=round(a/90)*90-a
        if 1<abs(turn)<20: f=Fit(inp,turn,jerk); z=f.build(); z,it,c=f.solve(z)
    # the definition says the limbs travel away from the body and one camera cannot tell an elbow bending along its ray
    # from the arm opening there: of two explanations that fit the images equally, the one that moves fewer joints
    if inp.candidate.clip.motion_pattern=='limb_away_from_body' and f.depth[3]['wrist']>.5:
        def arms(f_,z_):
            d=np.linalg.norm(f_.rig.fk(f_.angles(z_))@f_.Pim.T+f_.off-f_.u,axis=-1)/f_.scale
            j=[I(s_+'_'+n_) for s_ in ('left','right') for n_ in ('elbow','wrist')]
            return float((d[:,j]*f_.w[:,j]).sum()/max(f_.w[:,j].sum(),1e-9))
        g_=Fit(inp,f.turn,jerk,True); z_=g_.build(); z_,i_,c_=g_.solve(z_); it+=i_
        if arms(g_,z_)-arms(f,z)<.01: f,z,c=g_,z_,c_
    # second pass: align the main paths, then give back any end whose limb left the detections
    P1=f.rig.fk(f.angles(z)); lateral=int(np.argmax(np.abs(np.median(P1[:,I('left_hip')]-P1[:,I('right_hip')],0))))
    def miss(P):
        d=np.linalg.norm(P@f.Pim.T+f.off-f.u,axis=-1)/f.scale
        return {k:float((d[:,[I(n) for n in v]]*f.w[:,[I(n) for n in v]]).sum()/max(f.w[:,[I(n) for n in v]].sum(),1e-9)) for k,v in LIMB.items()}
    before=miss(P1); skip=set(); z1=z
    for attempt in range(5):
        f.pull,why=align.plan(P1,f.dist,f.Pim,f.scale,f.M[2],lateral,skip,f.plumbed)
        z,i2,c=f.solve(z1,40); it+=i2
        Pz=f.rig.fk(f.angles(z)); worse=[k for k,v in miss(Pz).items() if v-before[k]>.01]
        # alignment must not buy straightness with range of motion (the project's 85 % rule, against the unaligned fit)
        span=lambda Q: np.linalg.norm(np.ptp(Q-Q[:,:1],axis=0),axis=-1)
        w_,g_=span(P1),span(Pz); lost={j for j in range(1,24) if w_[j]>.08 and g_[j]<.85*w_[j]}
        if not (worse or lost) or not f.pull: break
        if lost:
            trunk=[n for n in ('head','pelvis') if I(n) in f.pull]
            ends_=align.ends(P1,f.dist)
            skip|=set(trunk or [n for n,(js,_) in ends_.items() if I(js[0]) in f.pull])
            continue
        pulled=[n for n,(js,_) in align.ends(P1,f.dist).items() if I(js[0]) in f.pull]
        hit=[n for n in pulled for k in worse if set(align.ends(P1,f.dist)[n][0])&set(LIMB[k])]
        skip|=set(hit or pulled)
    why={n:(w if n not in skip else 'left: aligning it cost range of motion or moved the limb off the detections') for n,w in why.items()}
    pose=f.sel.pose
    if 'DUMBBELL' in pose.equipment and pose.acting_side=='both':    # one weight in both hands
        spacing=dict(((a,b),d) for a,b,d in f.dist)[('left_wrist','right_wrist')]
        for outer in range(3):
            g=select_grip(f.rig.fk(f.angles(z)),NAMES,(pose.acting_side,),pose.grip,pose.hands_apart)
            if g.clearance_m>=0: break
            # the weight touches the arms that hold it: hands a little further apart
            f.dist=[(a,b,min(d-g.clearance_m+.006,spacing+.02)) if (a,b)==('left_wrist','right_wrist') else (a,b,d) for a,b,d in f.dist]   # at most 2 cm
            z,i2,c=f.solve(z,25); it+=i2
    for outer in range(5):
        P=f.rig.fk(f.angles(z))
        h=drawn_heights(P,f.floor)
        worst=max((float(-v.min()) for v in h.values()),default=0)
        rounds.append(round(worst*100,2))
        if worst<=.002 or outer==4: break
        for part,v in h.items():
            for t in np.nonzero(v<-.001)[0]:
                js=part_joints(part)
                if not js: continue
                k=min(js,key=lambda n:P[t,I(n)][1]); j=I(k)
                f.radius[t,j]=max(f.radius[t,j],P[t,j,1]-f.floor-v[t]+.003)
        z,i2,c=f.solve(z,25); it+=i2
    A=f.angles(z); P=f.rig.fk(A)
    info=dict(frames=f.T,K=f.K,iterations=it,idle_legs=bool(f.idle),drawn_pen_cm_per_round=rounds,
              still_fraction={k:round(v,2) for k,v in f.stillness.items()},planted=[NAMES[j] for j in f.spans],
              aligned=align.table(P,f.dist),alignment=why,
              miss_cm_change={k:round((v-before[k])*100,1) for k,v in miss(P).items()})
    return dict(joints=P,world_rotation=f.R,info=info)
