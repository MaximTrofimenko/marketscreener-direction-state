"""Participant 1 command line tools. No ML model or service is fabricated."""

from __future__ import annotations

import argparse
import csv
import os
import re
import subprocess
import sys
from pathlib import Path

from .common import ValidationError, load_json, sha256_file, utc_ms, utc_now, write_json
from .contracts import validate_request
from .evaluation import evaluate_suite, markdown_report
from .readiness import readiness
from .records import LABEL_COLUMNS, read_labels, read_predictions
from .release import freeze_release, record_holdout, verify_release
from .splits import SplitPlan

ROOT = Path(__file__).resolve().parents[2]


def build_parser():
    parser = argparse.ArgumentParser(description="MarketScreener participant 1 tools")
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate", help="Validate a contract file")
    validate.add_argument("kind", choices=("labels", "predictions", "request", "split"))
    validate.add_argument("path", type=Path)
    validate.add_argument("--now", help="UTC replay clock for historical request fixtures")
    split = sub.add_parser("split", help="Export eligible examples for a temporal split")
    split.add_argument("--labels", type=Path, required=True)
    split.add_argument("--split", choices=("train", "validation", "test"), required=True)
    split.add_argument("--config", type=Path, default=ROOT / "configs/split.json")
    split.add_argument("--output", type=Path, required=True)
    evaluate = sub.add_parser("evaluate", help="Independent model/baseline comparison")
    evaluate.add_argument("--labels", type=Path, required=True)
    evaluate.add_argument("--predictions", type=Path, required=True)
    evaluate.add_argument("--majority", type=Path)
    evaluate.add_argument("--rules", type=Path)
    evaluate.add_argument("--split", choices=("train", "validation", "test"), default="validation")
    evaluate.add_argument("--split-config", type=Path, default=ROOT / "configs/split.json")
    evaluate.add_argument("--evaluation-config", type=Path, default=ROOT / "configs/evaluation.json")
    evaluate.add_argument("--run-kind", choices=("development", "fixture_smoke", "final_holdout"), default="development")
    evaluate.add_argument("--release", type=Path)
    evaluate.add_argument("--rerun-reason")
    evaluate.add_argument("--output", type=Path, required=True)
    evaluate.add_argument("--overwrite", action="store_true")
    freeze = sub.add_parser("freeze", help="Freeze model, definitions, data and source hashes")
    for name in ("labels", "model-artifact", "feature-schema", "label-definition", "output"):
        freeze.add_argument("--" + name, type=Path, required=True)
    for name in ("model-version", "majority-version", "rules-version"):
        freeze.add_argument("--" + name, required=True)
    release = sub.add_parser("verify-release", help="Verify a frozen release")
    release.add_argument("path", type=Path)
    status = sub.add_parser("status", help="List pending team deliverables")
    status.add_argument("--output", type=Path, default=ROOT / "reports/readiness.json")
    reproduce = sub.add_parser("reproduce", help="Run clean CPU verification or the full team pipeline")
    reproduce.add_argument("--mode", choices=("smoke", "full"), default="smoke")
    reproduce.add_argument("--output", type=Path, default=ROOT / "reports/reproduction.json")
    return parser


def _evaluate(args):
    files = {"model": str(args.predictions)}
    if args.majority:
        files["majority"] = str(args.majority)
    if args.rules:
        files["rules"] = str(args.rules)
    if (args.output / "evaluation.json").exists() and (not args.overwrite or args.run_kind == "final_holdout"):
        raise ValidationError("Evaluation output exists; final holdout always needs a new output directory")
    release = None
    if args.split == "test" or args.run_kind == "final_holdout":
        if args.split != "test" or args.run_kind != "final_holdout" or not args.release:
            raise ValidationError("Test requires --run-kind final_holdout and --release")
        if set(files) != {"model", "majority", "rules"}:
            raise ValidationError("Final holdout requires model, majority and rules predictions")
        release = verify_release(ROOT, args.release)
        if sha256_file(args.labels) != release["artifacts"]["labels"]["sha256"]:
            raise ValidationError("Labels differ from the frozen release")
        # Alternate boundaries/metric definitions cannot bypass the frozen protocol.
        for path, relative in [(args.split_config, "configs/split.json"), (args.evaluation_config, "configs/evaluation.json")]:
            if sha256_file(path) != release["source_hashes"].get(relative):
                raise ValidationError(f"Evaluation configuration differs from release: {relative}")
    report = evaluate_suite(args.labels, files, args.split_config, args.evaluation_config, args.split, args.run_kind)
    if release:
        expected = {"model": release["model_version"], **release["baseline_versions"]}
        for name, version in expected.items():
            if report["results"][name]["model_version"] != version:
                raise ValidationError(f"Prediction model version differs from release: {name}")
        if report["results"]["model"]["feature_schema_version"] != release["feature_schema_version"]:
            raise ValidationError("Prediction feature schema differs from release")
        report["holdout_receipt"] = record_holdout(ROOT, args.release, release, report, rerun_reason=args.rerun_reason)
    args.output.mkdir(parents=True, exist_ok=True)
    write_json(args.output / "evaluation.json", report)
    (args.output / "evaluation.md").write_text(markdown_report(report), encoding="utf-8")
    return {"status": "evaluated", "run_kind": args.run_kind,
            "report": str(args.output / "evaluation.json"),
            "examples": report["results"]["model"]["overall"]["expected_examples"]}


def skipped_tests(output):
    """Number of skipped tests from the unittest summary, for example 'OK (skipped=3)'."""
    found = re.findall(r"^(?:OK|FAILED) \(.*?skipped=(\d+)", output, re.MULTILINE)
    return int(found[-1]) if found else 0


def _reproduce(args):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    env["PYTHONUTF8"] = "1"
    env["CUDA_VISIBLE_DEVICES"] = ""
    command = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
    result = subprocess.run(command, cwd=ROOT, env=env, text=True, encoding="utf-8", capture_output=True)
    checks = [{"id": "participant_1_tests", "returncode": result.returncode,
               "skipped_tests": skipped_tests(result.stderr),
               "stdout": result.stdout, "stderr": result.stderr}]
    pending = readiness(ROOT, ROOT / "configs/pipeline.json")
    passed = result.returncode == 0
    if args.mode == "full" and passed and pending["full_pipeline_ready"]:
        for step in pending["steps"]:
            cmd = [part.replace("{python}", sys.executable) for part in step["command"]]
            run = subprocess.run(cmd, cwd=ROOT, env=env, text=True, encoding="utf-8", capture_output=True)
            checks.append({"id": step["id"], "returncode": run.returncode,
                           "stdout": run.stdout, "stderr": run.stderr})
            if run.returncode:
                passed = False
                break
            missing_outputs = [p for p in step["expected_outputs"]
                               if not (ROOT / p).is_file() or not (ROOT / p).stat().st_size]
            if missing_outputs:
                checks[-1]["missing_outputs"] = missing_outputs
                passed = False
                break
            if step["id"] == "service_integration" and load_json(ROOT / "reports/service-integration.json").get("passed") is not True:
                checks[-1]["error"] = "Service integration receipt does not confirm success"
                passed = False
                break
        if passed:
            args_eval = argparse.Namespace(labels=ROOT / "data/derived/labels.csv",
                predictions=ROOT / "data/predictions/validation-model.csv",
                majority=ROOT / "data/predictions/validation-majority.csv",
                rules=ROOT / "data/predictions/validation-rules.csv", split="validation",
                split_config=ROOT / "configs/split.json", evaluation_config=ROOT / "configs/evaluation.json",
                run_kind="development", release=None, rerun_reason=None,
                output=ROOT / "reports/validation", overwrite=True)
            checks.append({"id": "independent_validation_evaluation", "result": _evaluate(args_eval)})
    if args.mode == "full" and not pending["full_pipeline_ready"]:
        passed = False
    report = {"created_at_utc": utc_now(), "python": sys.version.split()[0],
              "scope": "participant_1_cpu_smoke" if args.mode == "smoke" else "full_team_pipeline",
              "passed": passed, "checks": checks, "team_readiness": pending,
              "real_training_and_service_verified": args.mode == "full" and passed}
    write_json(args.output, report)
    return report, 0 if passed else 2


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        code = 0
        if args.command == "validate":
            if args.kind == "labels":
                result = {"valid": True, "rows": sum(1 for _ in read_labels(args.path))}
            elif args.kind == "predictions":
                result = {"valid": True, "rows": sum(1 for _ in read_predictions(args.path))}
            elif args.kind == "request":
                clock = utc_ms(args.now) if args.now else None
                result = {"valid": True, "items": validate_request(load_json(args.path), now_ms=clock)}
            else:
                SplitPlan.load(args.path)
                result = {"valid": True}
        elif args.command == "split":
            if args.labels.resolve() == args.output.resolve():
                raise ValidationError("Split export cannot overwrite the source labels")
            plan = SplitPlan.load(args.config)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            temporary = args.output.with_name(args.output.name + ".tmp")
            count = 0
            with temporary.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(LABEL_COLUMNS)
                for record in read_labels(args.labels):
                    if plan.reason(record, args.split) is None:
                        writer.writerow([record.symbol, record.timestamp, record.label,
                                         record.label_available_timestamp, record.segment_id, "true", ""])
                        count += 1
            temporary.replace(args.output)
            result = {"eligible_rows": count, "output": str(args.output)}
        elif args.command == "evaluate":
            result = _evaluate(args)
        elif args.command == "freeze":
            result = freeze_release(ROOT, args.output, labels=args.labels, model_artifact=args.model_artifact,
                                    feature_schema=args.feature_schema, label_definition=args.label_definition,
                                    model_version=args.model_version,
                                    baseline_versions={"majority": args.majority_version, "rules": args.rules_version})
        elif args.command == "verify-release":
            report = verify_release(ROOT, args.path)
            result = {"valid": True, "model_version": report["model_version"]}
        elif args.command == "status":
            result = readiness(ROOT, ROOT / "configs/pipeline.json")
            write_json(args.output, result)
            code = 0 if result["full_pipeline_ready"] else 2
        else:
            result, code = _reproduce(args)
        import json
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return code
    except (ValidationError, OSError, KeyError, TypeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
