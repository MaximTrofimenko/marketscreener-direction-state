"""Readiness reflects missing team deliverables; it does not invent success."""

from __future__ import annotations

from pathlib import Path

from .common import load_json, utc_now


def readiness(root, pipeline_path):
    root = Path(root)
    config = load_json(pipeline_path)
    results = []
    for step in config["steps"]:
        missing = [relative for relative in step["required_files"] if not (root / relative).is_file()]
        results.append({"id": step["id"], "owner": step["owner"],
                        "status": "ready_to_run" if not missing else "awaiting_deliverables",
                        "missing_files": missing, "command": step["command"],
                        "expected_outputs": step.get("expected_outputs", [])})
    return {"schema_version": "1.0.0", "checked_at_utc": utc_now(),
            "full_pipeline_ready": all(step["status"] == "ready_to_run" for step in results),
            "steps": results}
