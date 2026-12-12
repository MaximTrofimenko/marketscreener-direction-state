"""Loader/inference contracts use temporary synthetic bundles, never market files."""

import copy
import importlib.util
import pickle
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from marketscreener.baselines import MajorityBaseline, RulesBaseline, baselines_bundle_state
from marketscreener.common import ValidationError, load_json, sha256_file, utc_ms, write_json
from marketscreener.features import FEATURE_NAMES, FEATURE_SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[1]
ML_AVAILABLE = all(importlib.util.find_spec(name) for name in
                   ("numpy", "scipy", "sklearn", "joblib", "threadpoolctl"))
if ML_AVAILABLE:
    import numpy as np
    from marketscreener import model_bundle

    spec = importlib.util.spec_from_file_location("verify_participant4", ROOT / "scripts/verify_participant4.py")
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)


class StubClassifier:
    """Only the classifier type is inspected by the loader."""


class StubPipeline:
    def __init__(self):
        self.n_features_in_ = len(FEATURE_NAMES)
        self.classes_ = (-1, 0, 1)
        self.steps = [("model", StubClassifier())]
        self.probabilities = [0.2, 0.5, 0.3]

    def predict_proba(self, values):
        return np.asarray([self.probabilities for _ in values], dtype=float)


@unittest.skipUnless(ML_AVAILABLE, "Install pinned requirements.txt for model tests")
class ModelBundleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "manifests").mkdir()
        (self.root / "artifacts").mkdir()
        for name in ("feature-schema.json", "label-definition.json"):
            shutil.copy2(ROOT / "manifests" / name, self.root / "manifests" / name)
        self.request = load_json(ROOT / "fixtures/contracts/ready-request.json")
        self.now = utc_ms(self.request["generatedAt"])
        self.bundle = {
            **model_bundle.definitions(self.root),
            "model_version": "unit-test-v1", "selected_candidate": "stub",
            "data_origin": "synthetic_fixture", "environment": model_bundle.environment(),
            "use_rd": True, "selected_features": list(FEATURE_NAMES),
            "algorithm": "StubClassifier", "pipeline": StubPipeline(),
            "baselines": baselines_bundle_state(
                MajorityBaseline().fit([-1, 0, 0, 1]), RulesBaseline(),
                feature_schema_version=FEATURE_SCHEMA_VERSION),
        }
        self.save()

    def save(self):
        path = self.root / "artifacts/model.joblib"
        with path.open("wb") as stream:
            pickle.dump(self.bundle, stream, protocol=5)
        self.digest = sha256_file(path)
        manifest = {k: v for k, v in self.bundle.items() if k != "pipeline"}
        manifest["artifact_sha256"] = self.digest
        write_json(self.root / "manifests/model-manifest.json", manifest)
        write_json(self.root / "manifests/model-card.json", manifest)

    def load(self):
        return model_bundle.load_bundle(root=self.root, allow_fixture=True)

    def test_synthetic_bundle_requires_explicit_fixture_permission(self):
        with self.assertRaises(ValidationError):
            model_bundle.load_bundle(root=self.root)
        loaded = self.load()
        self.assertEqual(loaded["model_version"], "unit-test-v1")

    def test_bad_checksum_is_rejected_before_deserialization(self):
        with mock.patch.object(model_bundle.joblib, "load") as unpickle:
            with self.assertRaises(ValidationError):
                model_bundle.load_bundle(root=self.root, allow_fixture=True, expected_sha256="wrong")
        unpickle.assert_not_called()

    def test_wrong_environment_is_rejected_before_deserialization(self):
        path = self.root / "manifests/model-manifest.json"
        manifest = load_json(path)
        manifest["environment"]["numpy"] = "incompatible"
        write_json(path, manifest)
        with mock.patch.object(model_bundle.joblib, "load") as unpickle:
            with self.assertRaises(ValidationError):
                self.load()
        unpickle.assert_not_called()

    def test_formula_change_is_rejected_but_freezing_status_is_allowed(self):
        path = self.root / "manifests/feature-schema.json"
        schema = load_json(path)
        schema["status"] = "frozen"
        write_json(path, schema)
        self.load()
        schema["features"][0]["formula"] = "different formula"
        write_json(path, schema)
        with self.assertRaises(ValidationError):
            self.load()

    def test_wrong_model_class_order_is_rejected(self):
        self.bundle["pipeline"].classes_ = (1, 0, -1)
        self.save()
        with self.assertRaises(ValidationError):
            self.load()

    def test_manifest_disagreement_is_rejected(self):
        path = self.root / "manifests/model-manifest.json"
        manifest = load_json(path)
        manifest["model_version"] = "different-version"
        write_json(path, manifest)
        with self.assertRaises(ValidationError):
            self.load()

    def test_inconsistent_majority_state_is_rejected(self):
        self.bundle["baselines"]["majority"]["chosen_class"] = 1
        self.save()
        with self.assertRaises(ValidationError):
            self.load()

    def test_ready_uses_saved_probabilities_and_closed_bar_times(self):
        result = model_bundle.predict_ready(self.load(), self.request, now_ms=self.now)
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["prediction"], 0)
        self.assertEqual(result["probabilities"], [0.2, 0.5, 0.3])
        self.assertEqual(result["confidence"], 0.5)
        self.assertEqual(result["as_of_timestamp"], self.now)
        self.assertEqual(result["window_end_timestamp"], self.now - 60000)

    def test_future_stale_and_gapped_windows_are_rejected(self):
        bundle = self.load()
        for now in (self.now - 1, self.now + 3600000):
            with self.subTest(now=now), self.assertRaises(ValidationError):
                model_bundle.predict_ready(bundle, self.request, now_ms=now)
        broken = copy.deepcopy(self.request)
        broken["items"][0]["timestamps"][10] += 60000
        with self.assertRaises(ValidationError):
            model_bundle.predict_ready(bundle, broken, now_ms=self.now)

    def test_multiple_items_require_caller_batch_handling(self):
        request = copy.deepcopy(self.request)
        other = copy.deepcopy(request["items"][0])
        other["symbol"] = "OTHER_SYNTHETIC"
        request["items"].append(other)
        with self.assertRaises(ValidationError):
            model_bundle.predict_ready(self.load(), request, now_ms=self.now)

    def test_invalid_probability_vectors_are_rejected(self):
        bundle = self.load()
        values = np.asarray([[0.0] * len(FEATURE_NAMES)])
        for probabilities in ([0.5, 0.5], [0.5, 0.5, float("nan")],
                              [-0.1, 0.5, 0.6], [0.1, 0.1, 0.1]):
            with self.subTest(probabilities=probabilities):
                bundle["pipeline"].probabilities = probabilities
                with self.assertRaises(ValidationError):
                    model_bundle.predict_proba(bundle, values)

    def test_replay_verifier_accepts_matching_cases_and_rejects_disagreement(self):
        # The synthetic stub exercises the market-metadata branch of the verifier.
        # It exists only inside TemporaryDirectory and is never a delivery artifact.
        self.bundle["data_origin"] = "market"
        self.save()
        expected = model_bundle.predict_ready(self.load(), self.request, now_ms=self.now)
        replay = {"data_origin": "market", "split": "validation", "artifact_sha256": self.digest,
                  "absolute_tolerance": model_bundle.TOLERANCE,
                  "examples": [{"request": self.request, "now_ms": self.now,
                                "expected": expected, "offline_probabilities": expected["probabilities"]}]}
        path = self.root / "artifacts/validation-replay.json"
        write_json(path, replay)
        self.assertEqual(verifier.verify(self.root, self.digest)["verified_windows"], 1)
        replay["examples"][0]["offline_probabilities"] = [0.1, 0.6, 0.3]
        write_json(path, replay)
        with self.assertRaises(ValidationError):
            verifier.verify(self.root, self.digest)


if __name__ == "__main__":
    unittest.main()
