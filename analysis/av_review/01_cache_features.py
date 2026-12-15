"""Cache validation features/labels and train sample for exploratory analysis (no test)."""
import sys; sys.path.insert(0,'src')
from pathlib import Path
import numpy as np, joblib
from marketscreener.splits import SplitPlan
from marketscreener.training_data import build_tables
if __name__=='__main__':
    t=build_tables(Path('data/derived/history.csv'),Path('data/derived/labels.csv'),SplitPlan.load('configs/split.json'),('train','validation'),workers=3)
    for k,v in t.items(): np.savez('.build/av/%s.npz'%k,x=v.x.astype('f8'),y=v.y,ts=v.timestamps,sym=v.symbols.astype('U20'),low=v.low_activity)
    print({k:len(v.y) for k,v in t.items()})
