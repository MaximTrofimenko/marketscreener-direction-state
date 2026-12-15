"""RD lead by liquidity (train), and horizon profile of model score on validation."""
import sys,csv; sys.path.insert(0,'src'); sys.stdout.reconfigure(encoding='utf-8')
import numpy as np, joblib
from marketscreener.features import FEATURE_NAMES as F
from datetime import datetime,timezone
T=lambda d:int(datetime(2026,10,d,tzinfo=timezone.utc).timestamp()*1000)
segs={};closes={}
with open('data/derived/history.csv',newline='') as f:
    r=csv.reader(f); next(r); cur=None;rows=None
    for q in r:
        t=int(q[1])
        if t>=T(22): continue      # test period is not touched
        if q[8]!=cur: cur=q[8]; rows=segs.setdefault((q[0],cur),[])
        rows.append((t,float(q[2]),float(q[6]),float(q[7])))
segs={k:np.array(v) for k,v in segs.items()}
zero={}
for (s,_),a in segs.items(): z=zero.setdefault(s,[0,0]); z[0]+=(a[:,3]==0).sum(); z[1]+=len(a)
zs={s:z[0]/z[1] for s,z in zero.items()}
groups={'ликвидные, нулевых свечей <1%':lambda s:zs[s]<.01,'1-20%':lambda s:.01<=zs[s]<.2,'>20%':lambda s:zs[s]>=.2}
ks=list(range(-8,13))
for name,g in groups.items():
    per=[]
    for k in ks:
        U=[];V=[]
        for (s,_),a in segs.items():
            a=a[a[:,0]<T(16)]
            if len(a)<500 or not g(s): continue
            d=np.diff(a[:,1]); l=np.diff(np.log(a[:,2])); d=(d-d.mean())/d.std() if d.std() else d; l=np.clip(l/(l.std() or 1),-5,5)
            if k>=0: U.append(d[:len(d)-k]);V.append(l[k:])
            else: U.append(d[-k:]);V.append(l[:k])
        per.append(round(float(np.corrcoef(np.concatenate(U),np.concatenate(V))[0,1]),3))
    print(name,sum(map(g,zs)),'инстр.',dict(zip(ks,per)))
d=np.load('.build/av/validation.npz'); P=joblib.load('artifacts/model.joblib')['pipeline'].predict_proba(d['x']); score=P[:,2]-P[:,0]
pos={}
for (s,_),a in segs.items():
    for i,t in enumerate(a[:,0]): pos[(s,int(t))]=(a,i)
sel=np.random.default_rng(0).choice(len(score),400000,replace=False)
R={k:[] for k in range(1,11)};W=[];L=[]
for i in sel:
    s=str(d['sym'][i]) if False else None
    break
sy=d['sym'];ts=d['ts'];liq=[]
M=np.empty((len(sel),11))
for j,i in enumerate(sel):
    a,p=pos[(sy[i],int(ts[i]))]; M[j]=a[p:p+11,2]; liq.append(zs[sy[i]]<.01)
l=np.clip(np.diff(np.log(M),axis=1),-.02,.02); liq=np.array(liq); q=score[sel]
print('корр. оценки модели с доходностью минуты t+k: все',[round(float(np.corrcoef(q,l[:,k])[0,1]),3) for k in range(10)])
print('ликвидные',liq.mean(),[round(float(np.corrcoef(q[liq],l[liq][:,k])[0,1]),3) for k in range(10)])
print('группы',{n:sum(map(g,zs)) for n,g in groups.items()})
for nm,m in (('liq',liq),('illiq',~liq)):
    y=d['y'][sel][m];p=P[sel][m].argmax(1)-1;c=np.bincount((y+1)*3+p+1,minlength=9).reshape(3,3);print(nm,(2*c.diagonal()/(c.sum(0)+c.sum(1))).mean())
