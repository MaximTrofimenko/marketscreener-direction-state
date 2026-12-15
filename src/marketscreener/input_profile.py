"""Warnings about inputs that differ from the training data. They never block a forecast:
the customer's watchlist is dynamic, so a new ticker is expected.

manifests/input-profile.json is built from train only:
    python -m marketscreener.input_profile
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .common import ValidationError, load_json, write_json
from .features import FEATURE_NAMES, FEATURE_SCHEMA_VERSION, compute_features, window_from_matrix

ROOT = Path(__file__).resolve().parents[2]
PROFILE = "manifests/input-profile.json"


class InputProfile:
    def __init__(self, document: dict):
        if document.get("feature_schema_version") != FEATURE_SCHEMA_VERSION or document.get("fit_on") != "train_only":
            raise ValidationError("Input profile does not match the feature schema")
        self.symbols = frozenset(document["symbols"])
        self.ranges = {name: tuple(document["ranges"][name]) for name in FEATURE_NAMES}

    @classmethod
    def load(cls, path: Path) -> "InputProfile":
        return cls(load_json(path))

    def warnings(self, item: dict) -> list[str]:
        found = [] if item["symbol"] in self.symbols else ["unknown_symbol"]
        vector = compute_features(window_from_matrix(
            symbol=item["symbol"], timestamps=item["timestamps"], matrix=item["features"]))
        for name, value in zip(vector.names, vector.values, strict=True):
            low, high = self.ranges[name]
            if not low <= value <= high:
                found.append(f"feature_out_of_train_range:{name}")
        return found


def build(table) -> dict:
    """Exact min and max of every feature over eligible train windows."""
    return {"feature_schema_version": FEATURE_SCHEMA_VERSION, "fit_on": "train_only",
            "windows": len(table.y), "symbols": sorted(set(table.symbols)),
            "ranges": {name: [float(table.x[:, i].min()), float(table.x[:, i].max())]
                       for i, name in enumerate(FEATURE_NAMES)}}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the train input profile")
    parser.add_argument("--config", type=Path, default=ROOT / "configs/training.json")
    parser.add_argument("--output", type=Path, default=ROOT / PROFILE)
    args = parser.parse_args(argv)
    from .splits import SplitPlan
    from .training_data import build_tables
    config = load_json(args.config)
    tables = build_tables(ROOT / config["history"], ROOT / config["labels"],
                          SplitPlan.load(ROOT / config["split_config"]), ("train",), workers=config["workers"])
    write_json(args.output, build(tables["train"]))
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
