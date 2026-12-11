"""Verify supplied CSV hashes and publish metadata without raw observations."""

from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from marketscreener.common import ValidationError, load_json, sha256_file, utc_now, write_json


AUDIT_SUMMARY_FIELDS = (
    "zero_volume_rows", "flat_ohlc_rows", "zero_volume_percent", "flat_ohlc_percent",
    "symbols_observed_on_all_available_days", "checks_passed",
)


def summarize_audit(audit, manifest):
    """Read the original detailed audit or participant 2's compact report."""
    if "totals" in audit:
        if (audit["totals"]["rows"] != manifest["rows"]
                or audit["hash_checks"]["all_match"] is not True):
            raise ValidationError("Local independent audit does not match the supplied dataset")
        return {
            "row_level_source": "independent_local_audit",
            "zero_volume_rows": audit["totals"]["zero_volume_rows"],
            "flat_ohlc_rows": audit["totals"]["flat_ohlc_rows"],
            "zero_volume_percent": audit["coverage"]["zero_volume_percent"],
            "flat_ohlc_percent": audit["coverage"]["flat_ohlc_percent"],
            "symbols_observed_on_all_available_days": audit["coverage"]["symbols_observed_on_all_26_available_days"],
            "checks_passed": audit["checks_passed"],
        }

    hashes = audit.get("hash_checks", {})
    if (audit.get("rows") != manifest["rows"]
            or audit.get("files") != manifest["files_count"]
            or audit.get("bytes") != manifest["csv_bytes"]
            or hashes.get("all_match") is not True
            or hashes.get("files_verified") != manifest["files_count"]):
        raise ValidationError("Participant 2 audit does not match the supplied dataset")
    rows = audit["rows"]
    return {
        "row_level_source": "participant_2_data_audit",
        "zero_volume_rows": audit["zero_volume"],
        "flat_ohlc_rows": audit["flat_ohlc"],
        "zero_volume_percent": 100 * audit["zero_volume"] / rows if rows else 0.0,
        "flat_ohlc_percent": 100 * audit["flat_ohlc"] / rows if rows else 0.0,
    }


def main():
    package = ROOT / "marketscreener-2026-10-v1"
    download_path = package / "manifests/2026-10-download-manifest.json"
    download = load_json(download_path)
    supplied = load_json(package / "manifests/2026-10-verification.json")
    if sha256_file(download_path) != supplied["manifest_sha256"]:
        raise ValidationError("Supplied download manifest hash mismatch")
    entries = []
    for item in download["files"]:
        relative = f"raw/marketscreener/{item['date']}/{item['name']}"
        path = package / relative
        if not path.is_file() or path.stat().st_size != item["bytes"] or sha256_file(path) != item["sha256"]:
            raise ValidationError(f"CSV missing or changed: {relative}")
        entries.append({"path": relative, "date": item["date"], "symbol": Path(item["name"]).stem,
                        "rows": item["audit"]["rows"], "bytes": item["bytes"], "sha256": item["sha256"]})
    actual = {p.relative_to(package).as_posix() for p in package.glob("raw/marketscreener/*/*.csv")}
    if actual != {entry["path"] for entry in entries}:
        raise ValidationError("Actual CSV file set differs from manifest")
    manifest = {"schema_version": "1.0.0", "dataset_version": "marketscreener-2026-10-v1",
                "source": download["source"], "period": "2026-10", "timestamp_unit": "unix_milliseconds_utc",
                "files_count": len(entries), "csv_bytes": sum(f["bytes"] for f in entries),
                "rows": sum(f["rows"] for f in entries), "missing_dates": download["missing_dates"],
                "supplied_manifest_sha256": supplied["manifest_sha256"], "files": entries}
    write_json(ROOT / "manifests/dataset-manifest.json", manifest)
    manifest_sha = sha256_file(ROOT / "manifests/dataset-manifest.json")
    previous_path = ROOT / "reports/dataset-summary.json"
    previous = load_json(previous_path) if previous_path.exists() else {}
    audit_path = ROOT / "reports/data-audit.json"
    audit = load_json(audit_path) if audit_path.exists() else None
    audit_fields = summarize_audit(audit, manifest) if audit is not None else {}
    summary = {"schema_version": "1.0.0", "dataset_version": manifest["dataset_version"],
               "files": len(entries), "rows": manifest["rows"], "csv_bytes": manifest["csv_bytes"],
               "symbols": supplied["distinct_symbols"], "available_days": supplied["days_available"],
               "missing_dates": supplied["missing_dates"], "daily": supplied["daily"],
               "files_with_internal_gaps": supplied["files_with_internal_gaps"],
               "internal_missing_minutes": supplied["missing_minutes_within_file_spans"],
               "files_with_incomplete_day": supplied["files_with_incomplete_day"],
               "row_level_source": "supplied_verification_manifest",
               "raw_rows_not_included": True, "dataset_manifest_sha256": manifest_sha}
    # The compact report omits coverage/check details from the original audit.
    # Retain them only when they refer to the exact same verified CSV manifest.
    if previous.get("dataset_manifest_sha256") == manifest_sha:
        for key in AUDIT_SUMMARY_FIELDS:
            if key in previous:
                summary[key] = previous[key]
        summary["row_level_source"] = "retained_independent_audit_summary_for_identical_csvs"
    summary.update(audit_fields)
    write_json(ROOT / "reports/dataset-summary.json", summary)
    integrity = {"verified_at_utc": utc_now(), "csv_files_verified": len(entries), "all_hashes_match": True,
                 "file_set_matches": True, "supplied_manifest_sha256_matches": True,
                 "row_level_audit_repeated_in_this_command": False,
                 "note": "SHA-256 verification ties these exact CSVs to the previously audited data. Rows in the public manifest come from supplied per-file audit metadata."}
    write_json(ROOT / "reports/dataset-integrity.json", integrity)
    print(json.dumps({"csv_files_verified":len(entries),"rows":manifest["rows"],"all_hashes_match":True}))


if __name__ == "__main__":
    main()
