import sys; sys.path.insert(0,'src')
import numpy as np, joblib, json
from collections import Counter
from marketscreener.features import FEATURE_NAMES as F
sys.stdout.reconfigure(encoding='utf-8')
d=np.load('.build/av/validation.npz'); x,y,ts,sym=d['x'],d['y'],d['ts'],d['sym']
b=joblib.load('artifacts/model.joblib'); P=b['pipeline'].predict_proba(x); n=len(y)
cont=np.r_[False,(sym[1:]==sym[:-1])&(np.diff(ts)==60000)]
def mf(y,p):
    c=np.bincount((y+1)*3+(p+1),minlength=9).reshape(3,3); f=2*c.diagonal()/(c.sum(0)+c.sum(1)); return f.mean(),(c.trace()/c.sum()),f
def sw(p,win=10):
    """team metric: greedy match with latest unused true switch into same class in last 10 min"""
    tr=pr=ma=0; pend=[]; dl=0
    yl=y.tolist(); pl=p.tolist(); cl=cont.tolist()
    for i in range(n):
        if not cl[i]: pend=[]; continue
        if yl[i]!=yl[i-1]: tr+=1; pend.append((i,yl[i]))
        if pend and i-pend[0][0]>win: pend=[q for q in pend if i-q[0]<=win]
        if pl[i]!=pl[i-1]:
            pr+=1
            for k in range(len(pend)-1,-1,-1):
                if pend[k][1]==pl[i]: ma+=1; dl+=i-pend[k][0]; pend.pop(k); break
    return dict(pred=pr,false=round(1-ma/max(pr,1),4),missed=round(1-ma/tr,4),delay=round(dl/max(ma,1),2))
p0=P.argmax(1).astype(int)-1
def rep(name,p): 
    m=mf(y,p); runs=n/(1+(p[1:]!=p[:-1])[cont[1:]].sum()+(~cont).sum()); print(f'{name:28s} F1={m[0]:.4f} acc={m[1]:.4f} cls={np.round(m[2],3)} dur={runs:.2f}',sw(p))
rep('model argmax',p0)
g=np.random.default_rng(0); rep('uniform random',g.integers(-1,2,n))
i10=F.index('ret_10'); r=x[:,i10]; rep('rule ret10',np.where(r>5e-4,1,np.where(r<-5e-4,-1,0))); rep('rule ret10 reversed',np.where(r>5e-4,-1,np.where(r<-5e-4,1,0)))
# EMA smoothing + hysteresis, causal, resets at gaps
starts=np.flatnonzero(~cont); ends=np.r_[starts[1:],n]
def ema(a):
    o=P.copy()
    L=ends-starts; mx=L.max(); order=np.argsort(-L); s=starts[order]; l=L[order]
    prev=P[s].copy()
    for k in range(1,mx):
        m=int(np.searchsorted(-l,-k,side='left')); 
        idx=s[:m]+k; prev[:m]=a*P[idx]+(1-a)*prev[:m]; o[idx]=prev[:m]
    return o
def hyst(Q,margin):
    q=Q.argmax(1).tolist(); Ql=Q.tolist(); cl=cont.tolist(); o=[0]*n
    for i in range(n):
        if not cl[i] or Ql[i][q[i]]-Ql[i][o[i-1]]>margin: o[i]=q[i]
        else: o[i]=o[i-1]
    return np.array(o)-1
for m in (.03,.05,.1,.15,.2): rep(f'hysteresis {m}',hyst(P,m))
for a in (.5,.3,.2): 
    Q=ema(a); rep(f'ema {a}',Q.argmax(1)-1); rep(f'ema {a} hyst .05',hyst(Q,.05))
c=P.max(1)
for t in (.4,.45,.5,.55,.6,.7): 
    k=c>=t; m=mf(y[k],p0[k]); print('conf>=',t,'cover',round(k.mean(),3),'F1',round(m[0],4),'acc',round(m[1],4))
for lo,hi in zip((.33,.4,.5,.6,.7,.8,.9),(.4,.5,.6,.7,.8,.9,1.01)):
    k=(c>=lo)&(c<hi); print('calib',lo,hi,k.sum(),round(c[k].mean(),3),round((y==p0)[k].mean(),3))
# block bootstrap by symbol
u,inv=np.unique(sym,return_inverse=True); C=np.zeros((len(u),9)); np.add.at(C,(inv,(y+1)*3+(p0+1)),1)
bs=[]
for _ in range(1000):
    c_=C[g.integers(0,len(u),len(u))].sum(0).reshape(3,3); bs.append((2*c_.diagonal()/(c_.sum(0)+c_.sum(1))).mean())
print('symbol bootstrap F1 95%',np.percentile(bs,[2.5,97.5]))
for nm,k in (('last vol=0',d['low']),('vol>0',~d['low'])): print(nm,k.mean(),mf(y[k],p0[k])[:2],Counter(y[k].tolist()))
