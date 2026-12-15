"""Evaluate ordered model outputs without silently dropping missing forecasts."""

from __future__ import annotations

import hashlib
from collections import Counter

from .common import CLASSES, ValidationError, iso_ms, load_json, sha256_file, utc_now
from .metrics import Metrics
from .records import read_labels, read_predictions
from .splits import SplitPlan


def load_evaluation_config(path):
    config = load_json(path)
    if config.get("schema_version") != "1.0.0" or config.get("class_codes") != list(CLASSES):
        raise ValidationError("Unsupported evaluation schema or class order")
    edges = config.get("confidence_bin_edges", [])
    if len(edges) < 2 or edges[0] != 0 or edges[-1] != 1 or any(b <= a for a, b in zip(edges, edges[1:])):
        raise ValidationError("Confidence bin edges must increase from 0 to 1")
    delay = config.get("event_match_max_delay_minutes")
    if isinstance(delay, bool) or not isinstance(delay, int) or delay < 0:
        raise ValidationError("Event match delay must be a nonnegative integer")
    if not 0 < config.get("probability_sum_tolerance", 0) < .01:
        raise ValidationError("Invalid probability sum tolerance")
    return config


def evaluate_file(labels_path, predictions_path, split_plan: SplitPlan, split: str, config):
    def new_metrics():
        return Metrics(config["event_match_max_delay_minutes"], config["confidence_bin_edges"])

    total, by_day, by_symbol = new_metrics(), {}, {}
    exclusions = Counter()
    predictions = iter(read_predictions(predictions_path, config["probability_sum_tolerance"]))
    current = next(predictions, None)
    corpus_digest = hashlib.sha256()
    label_rows = 0
    model_version = feature_version = None
    for label in read_labels(labels_path):
        label_rows += 1
        reason = split_plan.reason(label, split)
        if reason:
            exclusions[reason] += 1
            continue
        if current is not None and current.key < label.key:
            raise ValidationError(f"Unexpected prediction key {current.key}; predictions must belong to eligible {split} examples only")
        prediction = current if current is not None and current.key == label.key else None
        if prediction:
            model_version, feature_version = prediction.model_version, prediction.feature_schema_version
            current = next(predictions, None)
        corpus_digest.update(f"{label.symbol}\t{label.timestamp}\t{label.label}\n".encode())
        day = iso_ms(label.timestamp + split_plan.bar_interval_ms)[:10]
        by_day.setdefault(day, new_metrics()).add(label, prediction)
        by_symbol.setdefault(label.symbol, new_metrics()).add(label, prediction)
        total.add(label, prediction)
    if current is not None:
        raise ValidationError(f"Unexpected prediction key {current.key} after the last eligible label")
    if not total.total:
        raise ValidationError(f"No eligible examples in {split}; an empty evaluation cannot pass")
    for metric in [total, *by_day.values(), *by_symbol.values()]:
        metric.finish()
    return {
        "labels_read": label_rows, "excluded_counts": dict(exclusions),
        "eligible_corpus_sha256": corpus_digest.hexdigest(),
        "prediction_file_sha256": sha256_file(predictions_path),
        "model_version": model_version, "feature_schema_version": feature_version,
        "overall": total.summary(),
        "by_day": {key: value.summary() for key, value in sorted(by_day.items())},
        "by_symbol": {key: value.summary() for key, value in sorted(by_symbol.items())},
    }


def evaluate_suite(labels_path, prediction_files: dict[str, str], split_path, evaluation_path,
                   split="validation", run_kind="development"):
    if "model" not in prediction_files:
        raise ValidationError("A model prediction file is required")
    plan, config = SplitPlan.load(split_path), load_evaluation_config(evaluation_path)
    if split == "test" and run_kind != "final_holdout":
        raise ValidationError("Test evaluation requires final_holdout and a verified frozen release")
    if run_kind == "final_holdout" and split != "test":
        raise ValidationError("final_holdout is only valid for the test split")
    results = {name: evaluate_file(labels_path, path, plan, split, config)
               for name, path in prediction_files.items()}
    if len({result["eligible_corpus_sha256"] for result in results.values()}) != 1:
        raise ValidationError("Models were not evaluated on the same eligible corpus")
    main = results["model"]["overall"]
    comparisons = {}
    for name, result in results.items():
        if name == "model":
            continue
        baseline = result["overall"]
        model_f1, baseline_f1 = main["covered"]["macro_f1"], baseline["covered"]["macro_f1"]
        comparisons[name] = {
            "covered_macro_f1_difference": model_f1 - baseline_f1 if model_f1 is not None and baseline_f1 is not None else None,
            "coverage_difference": main["coverage"] - baseline["coverage"],
            "end_to_end_accuracy_difference": main["end_to_end"]["accuracy_with_missing_as_wrong"] - baseline["end_to_end"]["accuracy_with_missing_as_wrong"],
            "covered_f1_has_same_expected_corpus_but_may_have_different_answered_subsets": True,
        }
    return {
        "schema_version": "1.0.0", "created_at_utc": utc_now(),
        "run_kind": run_kind, "split": split,
        "is_real_final_model_evaluation": run_kind == "final_holdout",
        "labels_sha256": sha256_file(labels_path),
        "split_config_sha256": sha256_file(split_path),
        "evaluation_config_sha256": sha256_file(evaluation_path),
        "metric_definitions": "docs/metrics.md",
        "overlapping_windows_are_not_independent_examples": True,
        "results": results, "comparisons": comparisons,
    }


def markdown_report(report):
    heading = "Контрактная проверка на искусственных данных" if report["run_kind"] == "fixture_smoke" else "Оценка модели"
    lines = [f"# {heading}", "", f"Тип запуска: `{report['run_kind']}`. Выборка: `{report['split']}`.", ""]
    if report["run_kind"] == "fixture_smoke":
        lines += ["Числа ниже проверяют работу оценщика и не являются качеством модели на рыночном датасете.", ""]
    lines += ["| Вариант | Примеров | Покрытие | Macro F1 на ответах | Accuracy с пропусками как ошибками |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for name, result in report["results"].items():
        m = result["overall"]
        f1 = m["covered"]["macro_f1"]
        f1_text = f"{f1:.4f}" if f1 is not None else "нет ответов"
        lines.append(f"| {name} | {m['expected_examples']} | {m['coverage']:.2%} | {f1_text} | {m['end_to_end']['accuracy_with_missing_as_wrong']:.4f} |")
    lines += ["", "| Вариант | Смены прогноза | Ложные по правилу 10 минут | В неверное на эту минуту состояние |",
              "| --- | ---: | ---: | ---: |"]
    for name, result in report["results"].items():
        changes = result["overall"]["state_changes"]
        rates = [f"{value:.2%}" if value is not None else "нет смен"
                 for value in (changes["false_switch_rate"], changes["wrong_state_switch_rate"])]
        lines.append(f"| {name} | {changes['predicted_switches']} | {rates[0]} | {rates[1]} |")
    lines += ["", "Показатели по дням, инструментам, классам, переключениям и диагностическим статусам сохранены в evaluation.json.",
              "Отсутствующие ответы учитываются в покрытии и сквозной оценке. Macro F1 считается только по полученным прогнозам; при разном покрытии он не является самостоятельным доказательством преимущества.", ""]
    return "\n".join(lines)
