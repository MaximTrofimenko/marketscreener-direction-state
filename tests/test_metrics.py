import unittest

from marketscreener.metrics import Metrics
from marketscreener.records import LabelRecord, PredictionRecord


class MetricTests(unittest.TestCase):
    def run_sequence(self, truth, predicted, offsets=None):
        metric=Metrics()
        base=1790812800000
        for i,(actual,forecast) in enumerate(zip(truth,predicted)):
            ts=base+(offsets[i] if offsets else i)*60000
            label=LabelRecord("A",ts,actual,ts+660000,"s",True,"")
            prediction=None if forecast is None else PredictionRecord("A",ts,"v1","f1","OK",forecast,tuple(float(forecast==v) for v in [-1,0,1]),"")
            metric.add(label,prediction)
        metric.finish()
        return metric.summary()

    def test_hand_calculated_confusion_macro_f1_and_coverage(self):
        result=self.run_sequence([-1,-1,0,0,1,1,0,-1],[-1,0,0,1,1,1,None,-1])
        self.assertEqual(result["covered"]["confusion_matrix"],[[2,1,0],[0,1,1],[0,0,2]])
        self.assertAlmostEqual(result["covered"]["macro_f1"],.7)
        self.assertAlmostEqual(result["covered"]["accuracy"],5/7)
        self.assertEqual(result["coverage"],7/8)
        self.assertEqual(result["end_to_end"]["accuracy_with_missing_as_wrong"],5/8)

    def test_state_switches_delay_and_durations(self):
        result=self.run_sequence([0,0,1,1,1,-1,-1,-1],[0,0,0,1,1,1,-1,-1])
        switches=result["state_changes"]
        self.assertEqual(switches["true_switches"],2)
        self.assertEqual(switches["matched_switches"],2)
        self.assertEqual(switches["mean_detection_delay_minutes"],1)
        self.assertEqual(switches["false_switch_rate"],0)
        self.assertEqual(result["true_state_durations"]["histogram_minutes"],{2:1,3:2})

    def test_false_switches_without_true_events(self):
        result=self.run_sequence([0,0,0,0],[0,1,0,0])
        self.assertEqual(result["state_changes"]["false_switches"],2)
        self.assertEqual(result["state_changes"]["false_switch_rate"],1)
        self.assertIsNone(result["state_changes"]["missed_switch_rate"])

    def test_gaps_and_missing_predictions_break_sequences(self):
        result=self.run_sequence([0,1],[0,1],[0,5])
        self.assertEqual(result["state_changes"]["true_switches"],0)
        self.assertEqual(result["state_changes"]["predicted_switches"],0)
        result=self.run_sequence([0,0,1],[0,None,1])
        self.assertEqual(result["state_changes"]["predicted_switches"],0)

    def test_no_predictions_is_not_a_good_zero_score(self):
        result=self.run_sequence([0,1],[None,None])
        self.assertEqual(result["coverage"],0)
        self.assertIsNone(result["covered"]["macro_f1"])
        self.assertEqual(result["end_to_end"]["accuracy_with_missing_as_wrong"],0)
