"""Versioned per-analysis evidence selection, separate from all-attempt accounting."""
from circuitpilot.task9_9_calibration_protocol import ProtocolError
from circuitpilot.task9_9_spec import digest

VERSION = "task9_9_analysis_resolution_v2"

def key(item):
    return (item["evaluation_id"], item["corner_id"], item["analysis"])

def resolve(results, links=()):
    """Never choose 'last'. Only a single, explicitly approved identical host-I/O retry.

    Production callers supply ledger receipts and binding; bare synthetic measurements
    remain supported for the historical unit tests, but cannot authorize a real retry.
    """
    groups = {}
    for result in results:
        groups.setdefault(key(result["item"]), []).append(result)
    selected, recovered = [], []
    for attempts in groups.values():
        mains = [r for r in attempts if not r.get("retry_of")]
        if len(mains) != 1: raise ProtocolError("one main attempt per planned analysis required")
        primary = mains[0]
        retries = [r for r in attempts if r.get("retry_of")]
        if len(retries) > 1: raise ProtocolError("only one identical approved retry")
        chosen = primary
        if retries:
            retry = retries[0]; approval = retry.get("retry_approval") or {}
            if (primary["measurement"]["event"] != "host_io"
                    or retry["retry_of"] != primary["run_id"] or retry["item"] != primary["item"]
                    or approval.get("status") != "approved" or approval.get("retry_of") != primary["run_id"]
                    or approval.get("classification") != "confirmed_temporary_host_io"
                    or approval.get("binding") != retry.get("binding")
                    or not approval.get("approval_record_id") or not approval.get("evidence_hash")
                    or retry.get("cost_verified") is not True or primary.get("cost_verified") is not True
                    or primary.get("process_input_hash") != retry.get("process_input_hash")
                    or not primary.get("process_input_hash")):
                raise ProtocolError("invalid retry evidence chain; not recoverable")
            chosen = retry
            if retry["measurement"]["event"] in {"valid_pass", "valid_hard_fail", "model_invalid"}:
                recovered.append(primary["run_id"])
        selected.append(chosen)
    selected_keys = {key(r["item"]) for r in selected}
    effective_links = {}
    for link in links:
        k = key(link["item"])
        if k in selected_keys: continue  # completed by an explicitly resumed schedule, not deleted
        prior = effective_links.get(k)
        if prior is None or prior["reason"] == "global_stop": effective_links[k] = link
    return {"measurements": selected, "links": list(effective_links.values()),
            "recovered_attempt_ids": recovered, "attempt_count": len(results),
            "resolved_analysis_count": len(selected), "version": VERSION}

def ledger_results(ledger):
    reviews = {r["run_id"]: r for r in ledger.records("model_clearance_applied")}
    output = []
    for row in ledger.rows():
        receipt = row.get("receipt", {})
        measurement = receipt.get("measurement", {"event": row.get("event", "cost_unknown")})
        action = receipt.get("action", {"session": "halt", "candidate": "stop", "acceptance": "none"})
        if row["run_id"] in reviews:
            action = reviews[row["run_id"]]["action"]
        output.append({"run_id": row["run_id"], "item": row["item"], "measurement": measurement,
            "action": action, "retry_of": row["retry_of"], "retry_approval": row["retry_approval"],
            "binding": ledger.binding, "cost_verified": row["state"] == "finished",
            "process_input_hash": row.get("process_input_hash")})
    return output

def fixture_pass(results):
    from circuitpilot.task9_9_calibration_fixtures import fixture_cases
    expected = {c["id"]: c["expected_event"] for c in fixture_cases()}
    measurements = resolve(results)["measurements"]
    return len(measurements) == 18 and all(r["measurement"]["event"] == expected.get(r["item"]["candidate_id"])
        and r["action"]["session"] == "continue" for r in measurements)
