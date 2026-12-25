"""Fixed-bone SMPL-24 rig driven by anatomical joint angles. World is y-up, neutral body faces +z, left is +x."""
import numpy as np
from scipy.spatial.transform import Rotation as Rot
NAMES=['pelvis','left_hip','right_hip','spine1','left_knee','right_knee','spine2','left_ankle','right_ankle','spine3','left_foot','right_foot',
       'neck','left_collar','right_collar','head','left_shoulder','right_shoulder','left_elbow','right_elbow','left_wrist','right_wrist','left_hand','right_hand']
PAR=[-1,0,0,0,1,2,3,4,5,6,7,8,9,9,9,12,13,14,16,17,18,19,20,21]
I=NAMES.index
F0=np.array([0,-.45,.893])                        # neutral foot: interior knee-ankle-foot angle 117 deg
SH_CONE=135.
def _ref(side):
    r=np.array([side*.7071,0,.7071]); d=np.array([0,-1.,0]); ax=np.cross(d,r); ax/=np.linalg.norm(ax)
    R=Rot.from_rotvec(ax*np.arccos(d@r)); e1=np.array([0,1.,0]); e2=np.cross(r,e1)
    return r,R,e1,e2/np.linalg.norm(e2)
# name, width, low, high (degrees). Project limits used: hinge interior >=15 deg (anatomy_constraints), ankle interior 35.1..164.9.
# The rest are textbook range-of-motion values chosen here (the project defines no per-axis table).
def _dofs():
    d=[('root_pos',3,None,None),('root_rot',3,None,None)]
    for k,rest in ((1,36),(2,20),(3,-35)):                                           # flex, side bend, twist
        d.append((f'spine{k}',3,(rest-25,-18,-15),(rest+30,18,15)))                  # flex is about the SMPL rest curve
    d.append(('neck',3,(-45,-35,-60),(50,35,60)))                                   # flex, side bend, twist
    for s,n in ((1,'left'),(-1,'right')):
        def m(lo,hi): return (lo,hi) if s>0 else (-hi,-lo)
        cz=m(-10,40)
        d.append((n+'_collar',2,(-25,cz[0]),(25,cz[1])))                            # protraction, elevation
        d.append((n+'_shoulder',2,(-SH_CONE,)*2,(SH_CONE,)*2))                      # swing, cone about forward-side
        d.append((n+'_shoulder_twist',1,(-110,),(110,)))
        d.append((n+'_elbow',1,(0,),(155,)))
        d.append((n+'_wrist',2,(-75,-35),(75,35)))                                  # flex, deviation
        hz=m(-30,60); ht=m(-45,45)
        d.append((n+'_hip',3,(-130,hz[0],ht[0]),(20,hz[1],ht[1])))                  # sx (negative=flex), abduction, twist
        d.append((n+'_knee',1,(0,),(160,)))
        d.append((n+'_ankle',2,(-45,-35),(48,35)))                                   # plantar+, toe-out (roll is invisible to joints)
    return d
DOFS=_dofs()
SL={}; _k=0
for n,w,lo,hi in DOFS: SL[n]=slice(_k,_k+w); _k+=w
ND=_k
LO=np.full(ND,-np.inf); HI=np.full(ND,np.inf)
for n,w,lo,hi in DOFS:
    if lo is not None: LO[SL[n]]=np.radians(lo); HI[SL[n]]=np.radians(hi)
def norm(v): return v/np.maximum(np.linalg.norm(v,axis=-1,keepdims=True),1e-12)
def E(rv): return Rot.from_rotvec(rv).as_matrix()
def axis(k,a):
    v=np.zeros(a.shape+(3,)); v[...,k]=a; return E(v.reshape(-1,3))
def mv(R,v): return np.einsum('tij,j->ti',R,v) if v.ndim==1 else np.einsum('tij,tj->ti',R,v)
def frame_of(x,y):
    x=norm(x); y=norm(y-(y*x).sum(-1,keepdims=True)*x); return np.stack([x,y,np.cross(x,y)],-1)

class Rig:
    def __init__(s,target,lengths_from):
        J=lengths_from
        s.len=np.array([0]+[float(np.median(np.linalg.norm(J[:,j]-J[:,PAR[j]],axis=1))) for j in range(1,24)])
        T=target; t=len(T); v=lambda a,b: T[:,I(b)]-T[:,I(a)]
        Rp=frame_of(v('right_hip','left_hip'),v('pelvis','spine1')); R3=frame_of(v('right_collar','left_collar'),v('spine3','neck'))
        def local(R,a,b): return norm(np.einsum('tji,tj->ti',R,v(a,b)).mean(0))
        def sym(R,a,b,c):
            l=local(R,a,b); r=local(R,a,c); m=norm(np.array([l[0]-r[0],l[1]+r[1],l[2]+r[2]])); return m,m*[-1,1,1]
        off={}
        lh,rh=sym(Rp,'pelvis','left_hip','right_hip'); off['left_hip'],off['right_hip']=lh,rh
        s1=local(Rp,'pelvis','spine1'); s1[0]=0; off['spine1']=norm(s1)
        off['left_collar'],off['right_collar']=sym(R3,'spine3','left_collar','right_collar')
        n=local(R3,'spine3','neck'); n[0]=0; off['neck']=norm(n)
        h=local(R3,'neck','head'); h[0]=0; off['head']=norm(h)
        l=local(R3,'left_collar','left_shoulder'); r=local(R3,'right_collar','right_shoulder')
        m=norm(np.array([l[0]-r[0],l[1]+r[1],l[2]+r[2]])); off['left_shoulder'],off['right_shoulder']=m,m*[-1,1,1]
        s.off={k:val*s.len[I(k)] for k,val in off.items()}
        s.Rref=Rot.from_matrix(Rp).mean().as_matrix()
    def fk(s,A):
        """A (T,ND) -> joints (T,24,3)"""
        t=len(A); P=np.zeros((t,24,3)); L=s.len; down=np.array([0,-1.,0]); up=-down
        a=lambda n:A[:,SL[n]]
        def put(name,R,vec): P[:,I(name)]=P[:,PAR[I(name)]]+mv(R,vec)
        P[:,0]=a('root_pos'); R0=np.einsum('ij,tjk->tik',s.Rref,E(a('root_rot')))
        for n in ('left_hip','right_hip','spine1'): put(n,R0,s.off[n])
        def spine(R,x): return R@axis(0,x[:,0])@axis(2,x[:,1])@axis(1,x[:,2])
        R1=spine(R0,a('spine1')); put('spine2',R1,up*L[I('spine2')])
        R2=spine(R1,a('spine2')); put('spine3',R2,up*L[I('spine3')])
        R3=spine(R2,a('spine3'))
        for n in ('neck','left_collar','right_collar'): put(n,R3,s.off[n])
        put('head',spine(R3,a('neck')),s.off['head'])
        for sg,n in ((1,'left'),(-1,'right')):
            c=a(n+'_collar'); Rc=R3@axis(1,c[:,0])@axis(2,c[:,1]); put(n+'_shoulder',Rc,s.off[n+'_shoulder'])
            r,Rr,e1,e2=_ref(sg); sw=a(n+'_shoulder')
            Ru=Rc@E(sw[:,:1]*e1+sw[:,1:]*e2)@Rr.as_matrix()@axis(1,a(n+'_shoulder_twist')[:,0]); put(n+'_elbow',Ru,down*L[I(n+'_elbow')])
            Rf=Ru@axis(0,-a(n+'_elbow')[:,0]); put(n+'_wrist',Rf,down*L[I(n+'_wrist')])
            w=a(n+'_wrist'); put(n+'_hand',Rf@axis(0,w[:,0])@axis(2,w[:,1]),down*L[I(n+'_hand')])
            h=a(n+'_hip'); Rh=R0@E(np.stack([h[:,0],0*h[:,0],h[:,1]],1))@axis(1,h[:,2]); put(n+'_knee',Rh,down*L[I(n+'_knee')])
            Rk=Rh@axis(0,a(n+'_knee')[:,0]); put(n+'_ankle',Rk,down*L[I(n+'_ankle')])
            k=a(n+'_ankle'); put(n+'_foot',Rk@axis(1,k[:,1])@axis(0,k[:,0]),F0*L[I(n+'_foot')])
        return P
    def ik(s,J):
        """Analytic decomposition of joint positions into the same angles (unclipped), so any skeleton can be range-checked."""
        t=len(J); A=np.zeros((t,ND)); v=lambda a,b: norm(J[:,I(b)]-J[:,I(a)]); up=np.array([0,1.,0]); down=-up
        def loc(R,d): return np.einsum('tji,tj->ti',R,d)
        def fill(b,w):
            # where a hinge is nearly straight its plane is undefined: take it from the neighbouring frames
            k=np.exp(-.5*(np.arange(-12,13)/4.)**2); pad=lambda x: np.concatenate([x[-12:],x,x[:12]])
            num=np.stack([np.convolve(pad(b[:,i]*w**2),k,'valid') for i in range(3)],1); den=np.convolve(pad(w**2),k,'valid')
            gl=(b*w[:,None]**2).sum(0)/max((w**2).sum(),1e-9)
            return norm(num+1e-3*gl+b*(w**2)[:,None])
        A[:,SL['root_pos']]=J[:,0]
        R0=frame_of(v('right_hip','left_hip'),v('pelvis','spine1')); 
        s1=s.off['spine1']/np.linalg.norm(s.off['spine1'])
        # align the measured pelvis frame to the rig's pelvis frame
        R0=R0@frame_of(np.array([1.,0,0]),s1).T
        A[:,SL['root_rot']]=Rot.from_matrix(np.einsum('ji,tjk->tik',s.Rref,R0)).as_rotvec()
        R3m=frame_of(v('right_collar','left_collar'),v('spine3','neck'))@frame_of(np.array([1.,0,0]),s.off['neck']).T
        R=R0; dirs=[v('spine1','spine2'),v('spine2','spine3')]
        for k in range(1,4):
            x=np.zeros((t,3))
            if k<3:
                d=loc(R,dirs[k-1]); x[:,1]=np.arcsin(np.clip(-d[:,0],-1,1)); x[:,0]=np.arctan2(d[:,2],d[:,1])
            else:
                M=np.einsum('tji,tjk->tik',R,R3m); e=Rot.from_matrix(M).as_euler('XZY'); x=e.copy()
            rest=np.einsum('tji,tjk->tik',R,R3m)
            x[:,2]=Rot.from_matrix(rest).as_euler('XZY')[:,2]/(4-k)
            A[:,SL[f'spine{k}']]=x; R=R@axis(0,x[:,0])@axis(2,x[:,1])@axis(1,x[:,2])
        R3=R
        d=loc(R3,v('neck','head')); h0=norm(s.off['head'])
        A[:,SL['neck']]=np.stack([np.arctan2(d[:,2],d[:,1])-np.arctan2(h0[2],h0[1]),np.arcsin(np.clip(-d[:,0],-1,1)),0*d[:,0]],1)
        wrap=lambda x:(x+np.pi)%(2*np.pi)-np.pi
        for sg,n in ((1,'left'),(-1,'right')):
            d=loc(R3,v(n+'_collar',n+'_shoulder')); c0=norm(s.off[n+'_shoulder'])
            # exact inverse of Ry(cy)Rz(cz)c0: Rz alone sets the height, Ry then sets the azimuth
            rr=np.hypot(c0[0],c0[1]); phi=np.arctan2(c0[1],c0[0]); q=np.arcsin(np.clip(d[:,1]/rr,-1,1))
            two=np.stack([wrap(q-phi),wrap(np.pi-q-phi)]); cz=two[np.abs(two).argmin(0),np.arange(t)]
            x=c0[0]*np.cos(cz)-c0[1]*np.sin(cz)
            cy=wrap(np.arctan2(-d[:,2],d[:,0])-np.arctan2(-c0[2],x))
            A[:,SL[n+'_collar']]=np.stack([cy,cz],1); Rc=R3@axis(1,cy)@axis(2,cz)
            u=v(n+'_shoulder',n+'_elbow'); f=v(n+'_elbow',n+'_wrist'); cos=np.clip((u*f).sum(1),-1,1); th=np.arccos(cos)
            b=fill(norm(f-cos[:,None]*u),np.sin(th)); ul=loc(Rc,u); bl=loc(Rc,b); bl=norm(bl-(bl*ul).sum(1)[:,None]*ul)
            Ru=np.stack([np.cross(-ul,bl),-ul,bl],-1)
            r,Rr,e1,e2=_ref(sg); ax=np.cross(np.tile(r,(t,1)),ul); ang=np.arccos(np.clip(ul@r,-1,1)); sw=norm(ax)*ang[:,None]
            A[:,SL[n+'_shoulder']]=np.stack([sw@e1,sw@e2],1)
            tw=np.einsum('ij,tkj,tkl->til',Rr.as_matrix(),E(sw),Ru) if False else Rr.as_matrix().T@np.transpose(E(sw),(0,2,1))@Ru
            A[:,SL[n+'_shoulder_twist']]=Rot.from_matrix(tw).as_rotvec()[:,1:2]
            A[:,SL[n+'_elbow']]=th[:,None]
            Rf=Rc@Ru@axis(0,-th); d=loc(Rf,v(n+'_wrist',n+'_hand'))
            A[:,SL[n+'_wrist']]=np.stack([np.arctan2(-d[:,2],-d[:,1]),np.arcsin(np.clip(d[:,0],-1,1))],1)
            u=v(n+'_hip',n+'_knee'); f=v(n+'_knee',n+'_ankle'); cos=np.clip((u*f).sum(1),-1,1); th=np.arccos(cos)
            ul=loc(R0,u)
            # knee plane: use the bend where bent, else the foot's forward direction
            foot=v(n+'_ankle',n+'_foot'); bb=norm(cos[:,None]*u-f)
            alt=norm(foot-(foot*u).sum(1)[:,None]*u); wk=np.sin(th)
            b=norm(fill(bb,wk)*np.clip(wk/.35,0,1)[:,None]+alt*(1-np.clip(wk/.35,0,1))[:,None])
            bl=loc(R0,b); bl=norm(bl-(bl*ul).sum(1)[:,None]*ul); Rh=np.stack([np.cross(-ul,bl),-ul,bl],-1)
            d0=np.tile(down,(t,1)); ax=np.cross(d0,ul); ang=np.arccos(np.clip((d0*ul).sum(1),-1,1)); sw=norm(ax)*ang[:,None]
            tw=np.transpose(E(sw),(0,2,1))@Rh
            A[:,SL[n+'_hip']]=np.stack([sw[:,0],sw[:,2],Rot.from_matrix(tw).as_rotvec()[:,1]],1)
            A[:,SL[n+'_knee']]=th[:,None]
            d=loc(R0@Rh@axis(0,th),foot); yaw=np.clip(np.arctan2(d[:,0],np.maximum(d[:,2],.2)),-1.2,1.2)
            d2=mv(axis(1,-yaw),d); pitch=wrap(np.arctan2(-d2[:,1],d2[:,2])-np.arctan2(-F0[1],F0[2]))
            A[:,SL[n+'_ankle']]=np.stack([pitch,yaw],1)
        for k in range(3,ND): A[:,k]=np.unwrap(A[:,k])
        A[:,SL['root_rot']]=_continuous(A[:,SL['root_rot']])
        return A
def _continuous(rv):
    out=rv.copy()
    for t in range(1,len(out)):
        n=np.linalg.norm(out[t])
        if n>1e-6:
            alt=out[t]*(1-2*np.pi/n)
            if np.linalg.norm(alt-out[t-1])<np.linalg.norm(out[t]-out[t-1]): out[t]=alt
    return out
