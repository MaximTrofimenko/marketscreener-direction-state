import csv
import tempfile
import unittest
from pathlib import Path

from marketscreener.common import ValidationError
from marketscreener.evaluation import evaluate_suite
from marketscreener.records import PREDICTION_COLUMNS

ROOT=Path(__file__).resolve().parents[1]
FIXTURES=ROOT/"fixtures/contracts"


class EvaluationTests(unittest.TestCase):
    def evaluate(self, predictions=None, **kw):
        return evaluate_suite(FIXTURES/"labels.csv", predictions or {"model":str(FIXTURES/"model.csv"),"majority":str(FIXTURES/"majority.csv"),"rules":str(FIXTURES/"rules.csv")},
                              ROOT/"configs/split.json",ROOT/"configs/evaluation.json",run_kind="fixture_smoke",**kw)

    def test_all_labels_are_counted_and_fixture_is_explicit(self):
        result=self.evaluate()
        model=result["results"]["model"]["overall"]
        self.assertEqual(model["expected_examples"],12)
        self.assertEqual(model["predicted_examples"],10)
        self.assertEqual(model["status_counts"],{"OK":10,"ERROR":1,"MISSING":1})
        self.assertFalse(result["is_real_final_model_evaluation"])
        self.assertEqual(len(result["results"]["model"]["by_symbol"]),2)

    def test_baselines_use_the_same_expected_corpus(self):
        result=self.evaluate()
        self.assertEqual(len({r["eligible_corpus_sha256"] for r in result["results"].values()}),1)
        self.assertEqual(result["results"]["rules"]["overall"]["covered"]["macro_f1"],1)

    def test_unexpected_prediction_is_not_silently_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"extra.csv"
            with path.open("w",newline="") as stream:
                w=csv.writer(stream)
                w.writerow(PREDICTION_COLUMNS)
                w.writerow(["AAA",1792238400000,"v1","f1","OK",0,0,1,0,""])
            with self.assertRaises(ValidationError): self.evaluate({"model":str(path)})

    def test_empty_prediction_file_has_zero_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"empty.csv"
            path.write_text(",".join(PREDICTION_COLUMNS)+"\n")
            result=self.evaluate({"model":str(path)})
            self.assertEqual(result["results"]["model"]["overall"]["coverage"],0)

    def test_test_cannot_be_used_as_development_split(self):
        with self.assertRaises(ValidationError): self.evaluate(split="test")
