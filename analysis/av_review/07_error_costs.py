"""Precision, recall, AUC and switch errors of the candidates; does the model predict or only hold a state?

Fits on train, scores validation only. Run 01_cache_features.py first. Writes .build/av/error-costs.json.
"""
import json, sys
import joblib
import numpy as np
sys.path.insert(0, "src")
from sklearn.metrics import roc_auc_score
from marketscreener.experiments import _fit, _pipeline
from marketscreener.features import FEATURE_NAMES as F

cfg = json.load(open("configs/training.json", encoding="utf-8"))
T, V = (np.load(f".build/av/{k}.npz") for k in ("train", "validation"))
tx, ty, x, y, ts, sym = T["x"], T["y"], V["x"], V["y"].astype(int), V["ts"], V["sym"]
n = len(y)
cont = np.r_[False, (sym[1:] == sym[:-1]) & (np.diff(ts) == 60000)]
no_rd = [i for i, f in enumerate(F) if not f.startswith("rd_")]
P = {"boosting-rd (v1)": joblib.load("artifacts/model.joblib")["pipeline"].predict_proba(x)}
P["logistic-rd"] = _fit(_pipeline("logistic", cfg), tx, ty).predict_proba(x)
P["boosting-no-rd"] = _fit(_pipeline("boosting", cfg), tx[:, no_rd], ty).predict_proba(x[:, no_rd])
P["logistic-no-rd"] = _fit(_pipeline("logistic", cfg), tx[:, no_rd], ty).predict_proba(x[:, no_rd])
ema = P["boosting-rd (v1)"].copy()
for i in np.flatnonzero(cont):
    ema[i] = (ema[i] + ema[i - 1]) / 2
P["v1 + EMA 0.5"] = ema
for w in (0.85, 0.7):  # fewer NEUTRAL answers: fewer missed moves, more false ones
    P[f"v1, NEUTRAL x {w}"] = P["boosting-rd (v1)"] * [1, w, 1]

def switches(p, window=10):
    true = pred = matched = 0
    pending = []
    for i, (c, a, b) in enumerate(zip(cont.tolist(), y.tolist(), p.tolist())):
        if not c:
            pending = []
        else:
            if a != last[0]: true += 1; pending.append((i, a))
            pending = [q for q in pending if i - q[0] <= window]
            if b != last[1]:
                pred += 1
                for k in range(len(pending) - 1, -1, -1):
                    if pending[k][1] == b: matched += 1; pending.pop(k); break
        last = (a, b)
    return {"false_switches": 1 - matched / pred, "missed_switches": 1 - matched / true}

def confusion(truth, p):
    return np.bincount((truth + 1) * 3 + p + 1, minlength=9).reshape(3, 3)

def scores(c):
    precision, recall = c.diagonal() / c.sum(0), c.diagonal() / c.sum(1)
    return precision, recall, 2 * precision * recall / (precision + recall)

out, classes = {}, {}
for name, prob in P.items():
    p = classes[name] = prob.argmax(1) - 1
    c = confusion(y, p); precision, recall, f1 = scores(c)
    out[name] = {
        "macro_f1": f1.mean(), "precision": precision.tolist(), "recall": recall.tolist(),
        "auc_macro_ovr": np.mean([roc_auc_score(y == k, prob[:, k + 1]) for k in (-1, 0, 1)]),
        "move_called_neutral": c[[0, 2], 1].sum() / c[[0, 2]].sum(),        # missed move
        "move_called_opposite": (c[0, 2] + c[2, 0]) / c[[0, 2]].sum(),
        "neutral_called_move": c[1, [0, 2]].sum() / c[1].sum(),             # false signal
        **switches(p)}
    print(name, {k: np.round(v, 4).tolist() for k, v in out[name].items()}, flush=True)

u, inv = np.unique(sym, return_inverse=True)
def per_symbol(p):
    t = np.zeros((len(u), 9)); np.add.at(t, (inv, (y + 1) * 3 + p + 1), 1); return t
rng = np.random.default_rng(0)
a, b = per_symbol(classes["boosting-rd (v1)"]), per_symbol(classes["logistic-rd"])
diff = []
for _ in range(1000):
    k = rng.integers(0, len(u), len(u))
    diff.append(scores(a[k].sum(0).reshape(3, 3))[2].mean() - scores(b[k].sum(0).reshape(3, 3))[2].mean())
out["boosting minus logistic, 95%"] = np.percentile(diff, [2.5, 97.5]).tolist()
print("boosting minus logistic F1, 95%", out["boosting minus logistic, 95%"])

# Holding a state: the newest label fully known at minute t is the label of t-10.
p = classes["boosting-rd (v1)"]
known = np.r_[np.zeros(10, bool), (sym[10:] == sym[:-10]) & (ts[10:] - ts[:-10] == 600000)]
old = np.r_[np.zeros(10, int), y[:-10]]
out["hold last known label"] = scores(confusion(y[known], old[known]))[2].mean()
out["v1 on the same minutes"] = scores(confusion(y[known], p[known]))[2].mean()
changed = cont & (y != np.r_[0, y[:-1]])
out["accuracy when true state has just changed"] = (p == y)[changed].mean()
out["accuracy when it continues"] = (p == y)[cont & ~changed].mean()
out["share of just changed"] = changed.sum() / cont.sum()
for k in list(out)[-5:]: print(k, out[k])
json.dump(out, open(".build/av/error-costs.json", "w"), indent=1, default=float)
