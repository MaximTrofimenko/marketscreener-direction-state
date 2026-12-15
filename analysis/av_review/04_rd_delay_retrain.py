"""Same boosting config; rd_* features taken from k minutes earlier. Train fit, validation score."""
import sys,json; sys.path.insert(0,'src'); import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier as H
from marketscreener.features import FEATURE_NAMES as F
cfg=json.load(open('configs/training.json'))['boosting']; rd=[i for i,f in enumerate(F) if f.startswith('rd_')]
D={k:np.load(f'.build/av/{k}.npz') for k in('train','validation')}; A={k:(v['x'],v['y'],v['ts'],v['sym']) for k,v in D.items()}
MAX=8
def lag(split,k):
    x,y,ts,s=A[split]; n=len(y); i=np.arange(n)
    ok=(i>=MAX); ok[MAX:]&=(s[MAX:]==s[:-MAX])&(ts[MAX:]-ts[:-MAX]==MAX*60000)   # same rows for all lags
    j=i[ok]; X=x[j].copy(); X[:,rd]=x[j-k][:,rd]; return X,y[j]
def f1(y,p): c=np.bincount((y.astype(int)+1)*3+p+1,minlength=9).reshape(3,3); return (2*c.diagonal()/(c.sum(0)+c.sum(1))).mean()
for k in (0,1,2,3,4,5,6,8):
    X,y=lag('train',k); m=H(**cfg,random_state=42,class_weight='balanced').fit(X,y); X,y=lag('validation',k); print('RD lag',k,'macroF1',round(f1(y,m.predict(X).astype(int)),4),flush=True)
keep=[i for i in range(len(F)) if i not in rd]; X,y=lag('train',0); m=H(**cfg,random_state=42,class_weight='balanced').fit(X[:,keep],y); X,y=lag('validation',0); print('no RD',round(f1(y,m.predict(X[:,keep]).astype(int)),4))
