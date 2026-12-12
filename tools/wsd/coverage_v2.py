#!/usr/bin/env python3
"""Count paired coverage with either diagnostic or receipt-bound thresholds."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.wsd import inventory_v2


def measure_coverage(report_path, expected_report_sha256, runtime_path, metadata_path, *, minimum):
    """Count pinned bytes only; the caller must validate the final receipt."""
    if not isinstance(expected_report_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_report_sha256):
        raise ValueError("trusted report hash is required")
    report_bytes = Path(report_path).read_bytes()
    actual = hashlib.sha256(report_bytes).hexdigest()
    if actual != expected_report_sha256:
        raise ValueError("paired report hash mismatch")
    report = json.loads(report_bytes)
    if not isinstance(report, dict):
        raise ValueError("paired report must be an object")
    inventory, evidence = inventory_v2.validate_inventory_bundle(runtime_path, metadata_path, with_evidence=True)
    result = inventory_v2.evaluated_coverage(report, inventory, minimum=minimum)
    return {"schema": "lexiread-wsd-evaluated-coverage-v2", "status": "diagnostic_unverified_receipt",
            "report_sha256": actual, "inventory_id": inventory["inventory_id"],
            "inventory_runtime_sha256": evidence["runtime_sha256"],
            **result}


def measure_verified_coverage(expected, receipt, report, *, report_sha256, config, source, source_observation,
                              predictions, cases, phase1_final_index, phase1_final_index_sha256,
                              runtime_path, metadata_path):
    """Verify the final receipt before applying its frozen coverage minimum."""
    from tools.wsd.identity_v2 import verify_coverage_bindings

    verified = verify_coverage_bindings(
        expected, receipt, report, report_sha256=report_sha256, config=config, source=source,
        source_observation=source_observation, predictions=predictions, cases=cases,
        phase1_final_index=phase1_final_index, phase1_final_index_sha256=phase1_final_index_sha256,
        inventory_bundle=(runtime_path, metadata_path))
    if not verified["source_reobserved"]:
        raise ValueError("coverage acceptance requires re-observed source and runtime")
    counts = measure_coverage(report, report_sha256, runtime_path, metadata_path,
                              minimum=verified["minimum_distinct_lemmas"])
    counts.update({"status": "verified", "receipt_sha256": verified["receipt_sha256"],
                   "coverage_counted": True, "minimum_distinct_lemmas": verified["minimum_distinct_lemmas"],
                   "receipt_bindings_verified": verified["receipt_bindings_verified"],
                   "live_artifacts_verified": verified["live_artifacts_verified"],
                   "source_reobserved": verified["source_reobserved"],
                   "model_identity": verified["model_identity"],
                   "custodian_independence": verified["custodian_independence"]})
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--report-sha256", required=True, help="independently pinned verified evaluation report hash")
    parser.add_argument("--inventory-runtime", required=True, type=Path)
    parser.add_argument("--inventory-metadata", required=True, type=Path)
    parser.add_argument("--minimum", type=int, help="diagnostic only; acceptance uses the frozen minimum")
    parser.add_argument("--receipt", type=Path, help="phase-2 final freeze receipt JSON")
    parser.add_argument("--receipt-sha256", help="independently pinned receipt digest")
    parser.add_argument("--acceptance-inputs", type=Path,
                        help="JSON with config, source, predictions, cases and phase-1 index pins")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    output = inventory_v2.require_private_metadata(args.out, inventory_v2.PRIVATE_ROOT)
    if args.receipt is not None or args.receipt_sha256 is not None or args.acceptance_inputs is not None:
        if not args.receipt or not args.receipt_sha256 or not args.acceptance_inputs or args.minimum is not None:
            parser.error("acceptance requires receipt, receipt-sha256 and acceptance-inputs, without --minimum")
        receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
        inputs = json.loads(args.acceptance_inputs.read_text(encoding="utf-8"))
        result = measure_verified_coverage(
            {"receipt_sha256": args.receipt_sha256}, receipt, args.report, report_sha256=args.report_sha256,
            config=inputs["config"], source=inputs["source"], source_observation=inputs["source_observation"],
            predictions=inputs["predictions"], cases=inputs["cases"], phase1_final_index=inputs["phase1_final_index"],
            phase1_final_index_sha256=inputs["phase1_final_index_sha256"],
            runtime_path=args.inventory_runtime, metadata_path=args.inventory_metadata)
    else:
        if args.minimum is None:
            parser.error("diagnostic mode requires --minimum")
        result = measure_coverage(args.report, args.report_sha256, args.inventory_runtime,
                                  args.inventory_metadata, minimum=args.minimum)
    payload = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    inventory_v2._publish_chunks(output, (payload,))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
