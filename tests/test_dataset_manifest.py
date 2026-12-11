"""Regression checks for the manifest command and both data-audit formats."""

import contextlib
import csv
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from marketscreener.common import ValidationError, load_json, sha256_file, write_json
from marketscreener.data import prepare as data_prepare


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/prepare_dataset_manifest.py"
SPEC = importlib.util.spec_from_file_location("dataset_manifest", SCRIPT)
dataset_manifest = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dataset_manifest)


class DatasetManifestTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for module in (dataset_manifest, data_prepare):
            patcher = mock.patch.object(module, "ROOT", self.root)
            patcher.start()
            self.addCleanup(patcher.stop)
        package = self.root / "marketscreener-2026-10-v1"
        self.raw = package / "raw/marketscreener/2026-10-01/TEST.csv"
        self.raw.parent.mkdir(parents=True)
        with self.raw.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(data_prepare.SOURCE_COLUMNS)
            for index in range(74):
                writer.writerow((1790812800000 + index * 60000, "TEST", 1,
                                 100, 100, 100, 100, 0, 1))
        relative = self.raw.relative_to(package).as_posix()
        entry = {"date": "2026-10-01", "name": "TEST.csv",
                 "bytes": self.raw.stat().st_size, "sha256": sha256_file(self.raw),
                 "audit": {"rows": 74}}
        download_path = package / "manifests/2026-10-download-manifest.json"
        write_json(download_path, {"source": "synthetic_fixture", "files": [entry],
                                   "missing_dates": []})
        write_json(package / "manifests/2026-10-verification.json", {
            "manifest_sha256": sha256_file(download_path), "distinct_symbols": 1,
            "days_available": 1, "missing_dates": [], "daily": {},
            "files_with_internal_gaps": 0, "missing_minutes_within_file_spans": 0,
            "files_with_incomplete_day": 1,
        })
        (package / "manifests/2026-10-sha256sums.txt").write_text(
            f"{entry['sha256']}  {relative}\n", encoding="utf-8")
        self.config_path = self.root / "configs/data.json"
        write_json(self.config_path, {
            "raw_directory": "marketscreener-2026-10-v1/raw/marketscreener",
            "raw_checksums": "marketscreener-2026-10-v1/manifests/2026-10-sha256sums.txt",
            "labels_output": "data/derived/labels.csv",
            "history_output": "data/derived/history.csv", "lookback_steps": 64,
            "horizon_bars": 10, "deadband_return": 0.0005,
            "persistence_fraction": 0.7,
            "label_definition": "manifests/label-definition.json",
        })
        (self.root / "reports").mkdir()
        (self.root / "manifests").mkdir()
        self.audit_path = self.root / "reports/data-audit.json"
        self.summary_path = self.root / "reports/dataset-summary.json"

    def prepare(self):
        with contextlib.redirect_stdout(io.StringIO()):
            data_prepare.prepare(self.config_path)

    def manifest(self):
        with contextlib.redirect_stdout(io.StringIO()):
            dataset_manifest.main()
        return load_json(self.summary_path)

    def write_detailed_audit(self):
        write_json(self.audit_path, {
            "totals": {"rows": 74, "zero_volume_rows": 74, "flat_ohlc_rows": 74},
            "hash_checks": {"all_match": True},
            "coverage": {"zero_volume_percent": 100.0, "flat_ohlc_percent": 100.0,
                         "symbols_observed_on_all_26_available_days": 1},
            "checks_passed": {"sha256_all_match": True},
        })

    def test_compact_audit_from_prepare_is_accepted_without_previous_summary(self):
        self.prepare()
        summary = self.manifest()
        self.assertEqual(summary["row_level_source"], "participant_2_data_audit")
        self.assertEqual(summary["rows"], 74)
        self.assertEqual(summary["zero_volume_rows"], 74)
        self.assertEqual(summary["flat_ohlc_rows"], 74)
        self.assertEqual(summary["zero_volume_percent"], 100.0)
        self.assertEqual(summary["flat_ohlc_percent"], 100.0)
        self.assertNotIn("checks_passed", summary)
        self.assertNotIn("symbols_observed_on_all_available_days", summary)

    def test_original_detailed_audit_is_still_accepted(self):
        self.write_detailed_audit()
        summary = self.manifest()
        self.assertEqual(summary["row_level_source"], "independent_local_audit")
        self.assertEqual(summary["symbols_observed_on_all_available_days"], 1)
        self.assertEqual(summary["checks_passed"], {"sha256_all_match": True})

    def test_manifest_prepare_manifest_retains_details_for_identical_csvs(self):
        self.write_detailed_audit()
        before = self.manifest()
        self.prepare()
        after = self.manifest()
        self.assertEqual(after["row_level_source"], "participant_2_data_audit")
        self.assertEqual(after["dataset_manifest_sha256"], before["dataset_manifest_sha256"])
        for key in dataset_manifest.AUDIT_SUMMARY_FIELDS:
            self.assertEqual(after[key], before[key])

    def test_compact_audit_does_not_inherit_details_for_a_different_manifest(self):
        self.write_detailed_audit()
        previous = self.manifest()
        previous["dataset_manifest_sha256"] = "different-dataset"
        write_json(self.summary_path, previous)
        self.prepare()
        summary = self.manifest()
        self.assertNotIn("checks_passed", summary)
        self.assertNotIn("symbols_observed_on_all_available_days", summary)

    def test_mismatched_compact_audit_is_rejected(self):
        self.prepare()
        correct = self.audit_path.read_text(encoding="utf-8")
        for field in ("rows", "files", "bytes", "all_match", "files_verified"):
            with self.subTest(field=field):
                audit = json.loads(correct)
                if field == "all_match":
                    audit["hash_checks"][field] = False
                elif field == "files_verified":
                    audit["hash_checks"][field] = 0
                else:
                    audit[field] += 1
                write_json(self.audit_path, audit)
                with self.assertRaises(ValidationError):
                    self.manifest()

    def test_mismatched_detailed_audit_is_rejected(self):
        self.write_detailed_audit()
        audit = load_json(self.audit_path)
        audit["totals"]["rows"] += 1
        write_json(self.audit_path, audit)
        with self.assertRaises(ValidationError):
            self.manifest()

    def test_changed_raw_csv_is_rejected_even_with_a_successful_audit(self):
        self.prepare()
        with self.raw.open("a", encoding="utf-8") as stream:
            stream.write("changed\n")
        with self.assertRaises(ValidationError):
            self.manifest()

    def test_missing_audit_retains_only_summary_for_identical_csvs(self):
        self.write_detailed_audit()
        before = self.manifest()
        self.audit_path.unlink()
        retained = self.manifest()
        self.assertEqual(retained["row_level_source"],
                         "retained_independent_audit_summary_for_identical_csvs")
        self.assertEqual(retained["checks_passed"], before["checks_passed"])
        retained["dataset_manifest_sha256"] = "different-dataset"
        write_json(self.summary_path, retained)
        fresh = self.manifest()
        self.assertEqual(fresh["row_level_source"], "supplied_verification_manifest")
        self.assertNotIn("checks_passed", fresh)


if __name__ == "__main__":
    unittest.main()
