"""Streaming classification and chronological state metrics."""

from __future__ import annotations

import math
from collections import Counter

from .common import CLASSES, CLASS_NAMES, MINUTE_MS
from .records import LabelRecord, PredictionRecord


def divide(numerator: float, denominator: float, *, empty=None):
    return numerator / denominator if denominator else empty


class Metrics:
    def __init__(self, max_delay_minutes: int = 10, bin_edges=(0, .5, .7, .9, 1)):
        self.matrix = [[0] * 3 for _ in CLASSES]
        self.expected_support = Counter()
        self.statuses = Counter()
        self.confidence_bins = Counter()
        self.bin_edges = tuple(bin_edges)
        self.total = self.covered = 0
        self.confidence_sum = self.brier_sum = self.log_loss_sum = 0.0
        self.max_delay_ms = max_delay_minutes * MINUTE_MS
        self.true_events = self.predicted_events = self.matched_events = self.wrong_state_events = 0
        self.delay_hist = Counter()
        self.true_run_hist = Counter()
        self.pred_run_hist = Counter()
        self.previous = None
        self.true_run = self.pred_run = 0
        self.previous_prediction = None
        self.pending_events = []

    def _flush_runs(self):
        if self.true_run:
            self.true_run_hist[self.true_run] += 1
        if self.pred_run:
            self.pred_run_hist[self.pred_run] += 1
        self.true_run = self.pred_run = 0

    def add(self, label: LabelRecord, prediction: PredictionRecord | None):
        self.total += 1
        self.expected_support[label.label] += 1
        self.statuses[prediction.status if prediction else "MISSING"] += 1
        continuous = self.previous is not None and (
            label.symbol == self.previous.symbol
            and label.segment_id == self.previous.segment_id
            and label.timestamp == self.previous.timestamp + MINUTE_MS
        )
        if not continuous:
            self._flush_runs()
            self.pending_events.clear()
            self.previous_prediction = None
        if continuous and label.label != self.previous.label:
            self.true_run_hist[self.true_run] += 1
            self.true_run = 0
            self.true_events += 1
            self.pending_events.append((label.timestamp, label.label))
        self.true_run += 1
        self.pending_events = [(ts, target) for ts, target in self.pending_events
                               if label.timestamp - ts <= self.max_delay_ms]

        predicted_class = None
        if prediction is not None and prediction.status == "OK":
            predicted_class = prediction.prediction
            self.covered += 1
            ti, pi = CLASSES.index(label.label), CLASSES.index(predicted_class)
            self.matrix[ti][pi] += 1
            probabilities = prediction.probabilities
            confidence = max(probabilities)
            self.confidence_sum += confidence
            self.brier_sum += sum((p - int(i == ti)) ** 2 for i, p in enumerate(probabilities))
            self.log_loss_sum -= math.log(max(probabilities[ti], 1e-15))
            for low, high in zip(self.bin_edges, self.bin_edges[1:]):
                if low <= confidence < high or (confidence == 1 and high == 1):
                    self.confidence_bins[f"{low:g}-{high:g}"] += 1
                    break
            if continuous and self.previous_prediction is not None:
                if predicted_class != self.previous_prediction:
                    self.pred_run_hist[self.pred_run] += 1
                    self.pred_run = 0
                    self.predicted_events += 1
                    self.wrong_state_events += predicted_class != label.label
                    for i in range(len(self.pending_events) - 1, -1, -1):
                        ts, target = self.pending_events[i]
                        if target == predicted_class:
                            self.matched_events += 1
                            self.delay_hist[(label.timestamp - ts) // MINUTE_MS] += 1
                            self.pending_events.pop(i)
                            break
            self.pred_run += 1
        elif self.pred_run:
            self.pred_run_hist[self.pred_run] += 1
            self.pred_run = 0
        self.previous_prediction = predicted_class
        self.previous = label

    @staticmethod
    def _run_summary(histogram):
        count = sum(histogram.values())
        return {
            "runs": count,
            "mean_minutes": divide(sum(length * n for length, n in histogram.items()), count),
            "max_minutes": max(histogram, default=None),
            "histogram_minutes": dict(sorted(histogram.items())),
        }

    def finish(self):
        self._flush_runs()
        self.previous = self.previous_prediction = None
        self.pending_events.clear()

    def summary(self):
        per_class = {}
        for i, code in enumerate(CLASSES):
            tp = self.matrix[i][i]
            support = sum(self.matrix[i])
            predicted_support = sum(row[i] for row in self.matrix)
            precision = divide(tp, predicted_support, empty=0.0)
            recall = divide(tp, support, empty=0.0)
            per_class[CLASS_NAMES[code]] = {
                "code": code, "precision": precision, "recall": recall,
                "f1": divide(2 * precision * recall, precision + recall, empty=0.0),
                "support_covered": support, "support_expected": self.expected_support[code],
                "end_to_end_recall": divide(tp, self.expected_support[code], empty=0.0),
            }
        correct = sum(self.matrix[i][i] for i in range(3))
        return {
            "expected_examples": self.total,
            "predicted_examples": self.covered,
            "coverage": divide(self.covered, self.total),
            "status_counts": dict(self.statuses),
            "covered": {
                "accuracy": divide(correct, self.covered),
                "macro_f1": sum(p["f1"] for p in per_class.values()) / 3 if self.covered else None,
                "macro_precision": sum(p["precision"] for p in per_class.values()) / 3 if self.covered else None,
                "macro_recall": sum(p["recall"] for p in per_class.values()) / 3 if self.covered else None,
                "weighted_f1": divide(sum(p["f1"] * p["support_covered"] for p in per_class.values()), self.covered),
                "confusion_matrix": self.matrix,
                "class_order": [CLASS_NAMES[c] for c in CLASSES],
                "per_class": per_class,
                "mean_max_probability": divide(self.confidence_sum, self.covered),
                "mean_multiclass_brier": divide(self.brier_sum, self.covered),
                "log_loss": divide(self.log_loss_sum, self.covered),
                "confidence_histogram": dict(self.confidence_bins),
            },
            "end_to_end": {
                "accuracy_with_missing_as_wrong": divide(correct, self.total),
                "macro_recall_with_missing_as_wrong": sum(p["end_to_end_recall"] for p in per_class.values()) / 3 if self.total else None,
            },
            "state_changes": {
                "true_switches": self.true_events,
                "predicted_switches": self.predicted_events,
                "matched_switches": self.matched_events,
                "false_switches": self.predicted_events - self.matched_events,
                "false_switch_rate": divide(self.predicted_events - self.matched_events, self.predicted_events),
                "wrong_state_switches": self.wrong_state_events,
                "wrong_state_switch_rate": divide(self.wrong_state_events, self.predicted_events),
                "missed_switches": self.true_events - self.matched_events,
                "missed_switch_rate": divide(self.true_events - self.matched_events, self.true_events),
                "mean_detection_delay_minutes": divide(sum(delay * n for delay, n in self.delay_hist.items()), self.matched_events),
                "delay_histogram_minutes": dict(sorted(self.delay_hist.items())),
                "match_window_minutes": self.max_delay_ms // MINUTE_MS,
            },
            "true_state_durations": self._run_summary(self.true_run_hist),
            "predicted_state_durations": self._run_summary(self.pred_run_hist),
        }
