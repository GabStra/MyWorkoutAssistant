"""Pull the dominant path (line or plane) of each moving end onto a world axis, as far as the image allows.
Rotations about the path's own centre keep its shape and range; nothing is flattened."""
import numpy as np
from scipy.spatial.transform import Rotation as Rot
from .rig import I
AXNAME=['x','y(vertical)','z']
MOVES_M=dict(wrist=.10,ankle=.10,pelvis=.08,head=.08,implement=.10)
MAX_DEG=25.          # further from every axis than this is a real diagonal
IMG_RMS_M, IMG_MAX_M, DEPTH_RMS_M = .035, .08, .12   # detector and depth uncertainty
def unit(v): return v/np.linalg.norm(v)
def yaw_to_axis(J):
    """Rotation about gravity that puts the lying direction (or, standing, the hip line) on a world axis."""
    t=np.median(J[:,I('neck')]-J[:,I('pelvis')],0); lying=abs(t[1])<.7*np.linalg.norm(t)
    h=t if lying else np.median(J[:,I('left_hip')]-J[:,I('right_hip')],0)
    a=np.degrees(np.arctan2(h[0],h[2])); turn=round(a/90)*90-a
    return Rot.from_euler('y',turn,degrees=True).as_matrix(), float(turn), 'lying/side: trunk' if lying else 'upright: hip line'
def path(P):
    X=P-P.mean(0); w,V=np.linalg.eigh(X.T@X/len(X)); w=w[::-1]; V=V[:,::-1]; share=w/max(w.sum(),1e-12)
    extent=float(np.ptp(X@V[:,0]))
    if share[0]>=.85: return 'line',unit(V[:,0]),extent
    if share[0]+share[1]>=.93: return 'plane',unit(V[:,2]),extent
    return 'free',unit(V[:,0]),extent
def nearest(v):
    k=int(np.argmax(np.abs(v))); e=np.zeros(3); e[k]=np.sign(v[k]) or 1.
    return e,k,float(np.degrees(np.arccos(min(abs(v[k]),1.))))
def ends(P,grips):
    out={}; shared=('left_wrist','right_wrist') in [tuple(g[:2]) for g in grips]
    if shared: out['implement']=(['left_wrist','right_wrist'],(P[:,I('left_wrist')]+P[:,I('right_wrist')])/2)
    for n in ([] if shared else ['left_wrist','right_wrist'])+['left_ankle','right_ankle','pelvis','head']: out[n]=([n],P[:,I(n)])
    return out
def moving(name,extent): return extent>=MOVES_M[name.split('_')[-1]]
def table(P,grips):
    out={}
    for name,(_,x) in ends(P,grips).items():
        kind,v,ext=path(x)
        if not moving(name,ext): continue
        _,k,ang=nearest(v)
        out[name]=dict(kind=kind,axis=('normal ' if kind=='plane' else '')+AXNAME[k],deg=round(ang,1),extent_cm=round(ext*100))
    return out
def cost(Q,P,Pim,scale,depth):
    d=np.linalg.norm((Q-P)@Pim.T,axis=-1)/scale
    return float(np.sqrt((d**2).mean())),float(d.max()),float(np.sqrt((((Q-P)@depth)**2).mean()))
def plan(P,grips,Pim,scale,depth,lateral,skip=(),plumbed=()):
    """``plumbed``: joints held plumb somewhere on their path. A straight path through such a place has its lean from
    where its two ends are seen: turning it about its middle moves both, the plumb one is held back, and the path bends
    into a hook."""
    E=ends(P,grips); info={n:path(x) for n,(_,x) in E.items()}; mirror=np.ones(3); mirror[lateral]=-1
    want={}; why={}; goal={}
    for n,(kind,v,ext) in info.items():
        if not moving(n,ext): continue
        if kind=='free': why[n]='left: path is neither a line nor a plane'; continue
        if kind=='line' and set(E[n][0])&set(plumbed): why[n]='left: a free weight seen plumb on it, so its lean is as seen'; continue
        want[n]=v
    pairs=set()
    # mirrored limbs share one direction, so their paths come out mirrored/parallel
    for a,b in (('left_wrist','right_wrist'),('left_ankle','right_ankle')):
        if a in want and b in want and info[a][0]==info[b][0]:
            m=want[b]*mirror; m=m*(np.sign(m@want[a]) or 1)
            if np.degrees(np.arccos(np.clip(want[a]@m,-1,1)))<45:    # one camera can split a mirrored pair this much in depth
                c=unit(want[a]+m); e,_,ang=nearest(c); tgt=e if ang<=MAX_DEG else c
                pairs|={a,b}; goal[a]=tgt; goal[b]=tgt*mirror
    targets={}
    for n,v in want.items():
        if n in skip: why[n]='left: aligning it cost over 15 % of a range of motion, or moved a limb off the detections'; continue
        e=goal.get(n)
        if e is None:
            e,_,ang=nearest(v)
            if ang>MAX_DEG: why[n]=f'left: {ang:.0f} deg from every axis (real diagonal)'; continue
        if v@e<0: e=-e
        x=E[n][1]; c=x.mean(0); ax=np.cross(v,e); s=np.linalg.norm(ax); th=np.arctan2(s,v@e)
        if np.degrees(th)<1: why[n]='already aligned'; continue
        for f in (1.,.75,.5,.25):
            R=Rot.from_rotvec(ax/s*th*f).as_matrix(); Q=c+(x-c)@R.T; rms,mx,dz=cost(Q,x,Pim,scale,depth)
            if rms<=IMG_RMS_M and mx<=IMG_MAX_M and dz<=DEPTH_RMS_M:
                for j in E[n][0]: targets[I(j)]=P[:,I(j)]+(Q-x)
                why[n]=('mirrored pair, ' if n in pairs else '')+f'pulled {np.degrees(th)*f:.0f} of {np.degrees(th):.0f} deg'
                break
        else: why[n]=f'left: evidence contradicts (even {np.degrees(th)*.25:.0f} deg shifts {rms*100:.0f} cm in the image, {dz*100:.0f} cm in depth)'
    return targets,why
