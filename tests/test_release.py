import json
import tempfile
import unittest
from pathlib import Path

from marketscreener.common import ValidationError, write_json
from marketscreener.release import freeze_release, verify_release, record_holdout
from marketscreener.contracts import FEATURE_COLUMNS


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        (self.root/"src").mkdir()
        (self.root/"src/evaluator.py").write_text("version = 1\n")
        (self.root/"labels.csv").write_text("synthetic fixture\n")
        (self.root/"model.bin").write_bytes(b"synthetic fixture, not a model")
        for name in ["features","labels-definition"]:
            write_json(self.root/(name+".json"),{"status":"frozen","version":"fixture-v1","data_origin":"synthetic_fixture",
                "lookback_steps":64,"input_columns":FEATURE_COLUMNS,"features":[{"name":"synthetic"}],
                "method":"fixed_horizon_return","horizon_bars":10,"future_data_allowed_for_labels_only":True,
                "parameter_selection_splits":["train","validation"]})
        self.manifest=self.root/"release.json"

    def freeze(self):
        return freeze_release(self.root,self.manifest,labels=self.root/"labels.csv",model_artifact=self.root/"model.bin",
                              feature_schema=self.root/"features.json",label_definition=self.root/"labels-definition.json",
                              model_version="fixture-v1",baseline_versions={"majority":"m1","rules":"r1"},fixture=True)

    def test_fixture_release_is_never_real_holdout(self):
        self.freeze()
        self.assertEqual(verify_release(self.root,self.manifest,allow_fixture=True)["purpose"],"fixture_only")
        with self.assertRaises(ValidationError): verify_release(self.root,self.manifest)

    def test_changed_model_or_source_fails(self):
        self.freeze()
        (self.root/"model.bin").write_bytes(b"changed")
        with self.assertRaises(ValidationError): verify_release(self.root,self.manifest,allow_fixture=True)

    def test_added_source_file_is_also_a_change(self):
        self.freeze()
        (self.root/"src/new.py").write_text("changed = True")
        with self.assertRaises(ValidationError): verify_release(self.root,self.manifest,allow_fixture=True)

    def test_unknown_release_purpose_is_not_accepted(self):
        self.freeze()
        data=json.loads(self.manifest.read_text())
        data["purpose"]="unknown"
        write_json(self.manifest,data)
        with self.assertRaises(ValidationError): verify_release(self.root,self.manifest)

    def test_frozen_manifest_cannot_be_overwritten(self):
        self.freeze()
        with self.assertRaises(ValidationError): self.freeze()

    def test_empty_frozen_feature_list_fails(self):
        path=self.root/"features.json"
        data=json.loads(path.read_text())
        data["features"]=[]
        write_json(path,data)
        with self.assertRaises(ValidationError): self.freeze()

    def test_forbidden_label_method_fails(self):
        path=self.root/"labels-definition.json"
        data=json.loads(path.read_text())
        data["method"]="triple_barrier"
        write_json(path,data)
        with self.assertRaises(ValidationError): self.freeze()

    def test_test_based_label_parameter_selection_fails(self):
        path=self.root/"labels-definition.json"
        data=json.loads(path.read_text())
        data["parameter_selection_splits"]=["test"]
        write_json(path,data)
        with self.assertRaises(ValidationError): self.freeze()

    def test_changed_holdout_rerun_needs_an_explanation(self):
        release=self.freeze()
        report={"results":{"model":{"prediction_file_sha256":"a"}},"labels_sha256":"labels"}
        record_holdout(self.root,self.manifest,release,report)
        report["results"]["model"]["prediction_file_sha256"]="b"
        with self.assertRaises(ValidationError): record_holdout(self.root,self.manifest,release,report)
        receipt=record_holdout(self.root,self.manifest,release,report,rerun_reason="corrected input adapter")
        self.assertEqual(receipt["previous_runs"],1)
