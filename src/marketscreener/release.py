"""Freeze exact artifacts before the final holdout evaluation."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .common import ValidationError, load_json, sha256_file, utc_now, write_json
from .contracts import FEATURE_COLUMNS


def source_hashes(root):
    root = Path(root)
    files = set(root.glob("src/**/*.py")) | set(root.glob("configs/*.json")) | set(root.glob("schemas/*.json"))
    files |= set(root.glob("scripts/*.py"))
    for relative in ("pyproject.toml", "requirements.txt", ".python-version", "manifests/contracts.json"):
        if (root / relative).is_file():
            files.add(root / relative)
    return {path.relative_to(root).as_posix(): sha256_file(path) for path in sorted(files)}


def freeze_release(root, output, *, labels, model_artifact, feature_schema,
                   label_definition, model_version, baseline_versions, fixture=False):
    root, output = Path(root).resolve(), Path(output).resolve()
    if output.exists():
        raise ValidationError("Release manifest already exists; use a new release filename")
    if not model_version or set(baseline_versions) != {"majority", "rules"} or not all(baseline_versions.values()):
        raise ValidationError("Explicit model, majority and rules versions are required")
    frozen_sources = source_hashes(root)
    artifacts = {}
    for role, path in {"labels": labels, "model_artifact": model_artifact,
                       "feature_schema": feature_schema, "label_definition": label_definition}.items():
        path = Path(path).resolve()
        if not path.is_file() or not path.stat().st_size:
            raise ValidationError(f"Required nonempty artifact missing: {role}: {path}")
        # Relative paths remain portable when a teammate clones the repository.
        try:
            relative = path.relative_to(root).as_posix()
        except ValueError as exc:
            raise ValidationError(f"Keep release inputs inside the checkout (they may be gitignored): {role}") from exc
        artifacts[role] = {"path": relative, "sha256": sha256_file(path), "bytes": path.stat().st_size}
    for role in ("feature_schema", "label_definition"):
        description = load_json(root / artifacts[role]["path"])
        if not isinstance(description, dict) or description.get("status") != "frozen":
            raise ValidationError(f"{role} must explicitly have status=frozen")
        if not description.get("version"):
            raise ValidationError(f"{role} needs an explicit version")
        if not fixture and description.get("data_origin") == "synthetic_fixture":
            raise ValidationError("Synthetic fixture definitions cannot authorize real holdout evaluation")
        if role == "feature_schema":
            if description.get("lookback_steps") != 64 or description.get("input_columns") != FEATURE_COLUMNS or not description.get("features"):
                raise ValidationError("Frozen feature schema requires 64 input steps, canonical columns and a nonempty feature list")
        else:
            method = str(description.get("method", "")).lower().replace("_", " ").replace("-", " ")
            if not method or "triple" in method or "tripple" in method:
                raise ValidationError("Label method must be explicit and must not use triple barrier")
            horizon = description.get("horizon_bars")
            if isinstance(horizon, bool) or not isinstance(horizon, int) or horizon < 1:
                raise ValidationError("Frozen label definition requires a positive integer horizon")
            if description.get("future_data_allowed_for_labels_only") is not True:
                raise ValidationError("Frozen definition must explicitly restrict future data to labels")
            selection = description.get("parameter_selection_splits", [])
            if not selection or not set(selection) <= {"train", "validation"}:
                raise ValidationError("Label parameters must be selected on train/validation only")
            split_path = root / "configs/split.json"
            if split_path.exists() and load_json(split_path)["label_horizon_bars"] != horizon:
                raise ValidationError("Label horizon differs from the split protocol")
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    report = {
        "schema_version": "1.0.0", "frozen_at_utc": utc_now(), "git_commit": commit,
        "purpose": "fixture_only" if fixture else "real_holdout_release",
        "model_version": model_version, "baseline_versions": baseline_versions,
        "artifacts": artifacts, "source_hashes": frozen_sources,
        "feature_schema_version": load_json(root / artifacts["feature_schema"]["path"])["version"],
        "label_definition_version": load_json(root / artifacts["label_definition"]["path"])["version"],
    }
    write_json(output, report)
    return report


def verify_release(root, path, *, allow_fixture=False):
    root, path = Path(root).resolve(), Path(path)
    report = load_json(path)
    if report.get("schema_version") != "1.0.0":
        raise ValidationError("Unsupported release schema")
    if report.get("purpose") != "real_holdout_release" and not allow_fixture:
        raise ValidationError("A fixture release cannot authorize final model evaluation")
    artifacts = report.get("artifacts", {})
    if set(artifacts) != {"labels", "model_artifact", "feature_schema", "label_definition"} or not report.get("source_hashes"):
        raise ValidationError("Release is incomplete")
    if source_hashes(root) != report["source_hashes"]:
        raise ValidationError("Frozen source/configuration file set or contents changed")
    entries = [(entry["path"], entry["sha256"]) for entry in artifacts.values()]
    entries += list(report["source_hashes"].items())
    for relative, expected in entries:
        target = (root / relative).resolve()
        if not target.is_relative_to(root):
            raise ValidationError("Release paths must stay inside the checkout")
        if not target.is_file() or sha256_file(target) != expected:
            raise ValidationError(f"Frozen input changed or missing: {relative}")
    return report


def record_holdout(root, release_path, release, report, *, rerun_reason=None):
    root = Path(root)
    ledger_path = root / "reports/holdout-ledger.jsonl"
    release_sha = sha256_file(release_path)
    current = {name: result["prediction_file_sha256"] for name, result in report["results"].items()}
    previous = []
    if ledger_path.exists():
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                previous.append(json.loads(line))
    if previous and not rerun_reason:
        identical = any(entry["release_sha256"] == release_sha and entry["prediction_sha256"] == current for entry in previous)
        if not identical:
            raise ValidationError("Holdout was evaluated before. A changed rerun needs --rerun-reason and remains disclosed in the ledger")
    receipt = {
        "evaluated_at_utc": utc_now(), "release_sha256": release_sha,
        "prediction_sha256": current, "model_version": release["model_version"],
        "labels_sha256": report["labels_sha256"], "rerun_reason": rerun_reason,
        "previous_runs": len(previous),
    }
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(receipt, ensure_ascii=False, allow_nan=False) + "\n")
    return receipt
