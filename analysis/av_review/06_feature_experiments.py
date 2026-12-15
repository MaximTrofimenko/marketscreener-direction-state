"""Validation-only feature experiments for v2. The test split is never loaded.

Fits the v1 boosting on train with extra features and compares Macro F1 and the switch rate.
Run 01_cache_features.py first. Writes .build/av/experiments.json.
"""
import csv, json, sys, time
from pathlib import Path
sys.path.insert(0, "src")
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from marketscreener.experiments import quality
from marketscreener.features import FEATURE_NAMES as F

CACHE = Path(".build/av")
data = {k: np.load(CACHE / f"{k}.npz") for k in ("train", "validation")}
last = int(data["validation"]["ts"].max())

# Per-candle activity, taken from history.csv. Rows after validation are skipped, not used.
file = CACHE / "activity.npz"
if not file.exists():
    sym, ts, vol, rd, rng = [], [], [], [], []
    with open("data/derived/history.csv", encoding="utf-8", newline="") as stream:
        for r in csv.DictReader(stream):
            t = int(r["timestamp"])
            if t <= last:
                sym.append(r["symbol"]); ts.append(t); vol.append(float(r["volume"])); rd.append(float(r["rd_value"]))
                rng.append(float(r["high"]) == float(r["low"]))
    np.savez(file, sym=np.array(sym), ts=np.array(ts), vol=np.array(vol), rd=np.array(rd), flat=np.array(rng))
a = np.load(file)
names, first = np.unique(a["sym"], return_index=True)  # history is sorted by symbol
code = {s: i for i, s in enumerate(names)}
key = lambda s, t: np.array([code[v] for v in s], dtype=np.int64) * 10**13 + t
index = key(a["sym"], a["ts"])
zero = np.r_[0, np.cumsum(a["vol"] == 0)]
flat = np.r_[0, np.cumsum(a["flat"])]
rd1, rd2 = np.r_[0, np.cumsum(a["rd"])], np.r_[0, np.cumsum(a["rd"] ** 2)]
extra = {}
for split, d in data.items():
    at = np.searchsorted(index, key(d["sym"], d["ts"]))
    assert (index[at] == key(d["sym"], d["ts"])).all()
    mean = (rd1[at + 1] - rd1[at - 63]) / 64
    std = np.sqrt(np.maximum((rd2[at + 1] - rd2[at - 63]) / 64 - mean ** 2, 1e-12))
    extra[split] = {
        "zero": np.c_[a["vol"][at] == 0, a["vol"][at - 1] == 0, (zero[at + 1] - zero[at - 63]) / 64,
                      (flat[at + 1] - flat[at - 63]) / 64],
        "rdnorm": np.c_[(a["rd"][at] - mean) / std, std],
    }
base = [i for i, n in enumerate(F)]
no_rd = [i for i, n in enumerate(F) if not n.startswith("rd_")]
cfg = json.load(open("configs/training.json", encoding="utf-8"))
v = data["validation"]
cont = (v["sym"][1:] == v["sym"][:-1]) & (np.diff(v["ts"]) == 60000)
cache = {k: (d["x"], d["y"]) for k, d in data.items()}
out = {}
def run(name, cols, groups=(), **params):
    mats = {k: np.column_stack([cache[k][0][:, cols], *[extra[k][g] for g in groups]]) for k in data}
    start = time.time()
    model = HistGradientBoostingClassifier(**{**cfg["boosting"], "random_state": cfg["seed"],
                                              "class_weight": cfg["class_weight"], **params}).fit(mats["train"], cache["train"][1])
    p = model.predict_proba(mats["validation"])
    q = quality(cache["validation"][1], p)
    smooth = p.copy()  # EMA 0.5 inside continuous runs, as in marketscreener.smoothing
    for i in np.flatnonzero(cont) + 1:
        smooth[i] = (p[i] + smooth[i - 1]) / 2
    out[name] = {"macro_f1": q["macro_f1"], "ema_macro_f1": quality(cache["validation"][1], smooth)["macro_f1"],
                 "ema_switch_rate": float((np.diff(smooth.argmax(1)) != 0)[cont].mean()), "switch_rate": float((np.diff(p.argmax(1)) != 0)[cont].mean()),
                 "low_volume_f1": quality(cache["validation"][1][v["low"]], p[v["low"]])["macro_f1"],
                 "seconds": round(time.time() - start)}
    print(name, out[name], flush=True)
    (CACHE / ("experiments.json" if len(sys.argv) == 1 else "experiments-extra.json")).write_text(json.dumps(out, indent=1), encoding="utf-8")
RUNS = [("v1", base), ("v1 + zero volume", base, ["zero"]), ("v1 + normalized RD", base, ["rdnorm"]),
        ("v1 + both", base, ["zero", "rdnorm"]), ("v1 + both, 300 trees", base, ["zero", "rdnorm"]),
        ("v1, 300 trees", base), ("no RD", no_rd), ("no RD + zero volume", no_rd, ["zero"])]
for name, *args in RUNS:
    if len(sys.argv) == 1 or name in sys.argv[1:]:  # optional run names limit the work
        run(name, *args, **({"max_iter": 300, "max_leaf_nodes": 63} if "300 trees" in name else {}))
