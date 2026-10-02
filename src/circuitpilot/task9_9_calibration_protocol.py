"""Prospective calibration control contract; no physical requirements are changed."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

VERSION = "task9_9_calibration_control_v1"
PURPOSES = {"fixture_calibration", "ota_calibration", "ota_holdout"}
MODES = {"full", "hierarchical"}
TARGETS = {"ordinary_calibration", "measurement_control", "negative_control", "required_positive"}
EVENTS = {"valid_pass", "valid_hard_fail", "model_invalid", "simulation_error", "timeout",
          "missing_evidence", "parse_error", "coordinate_error", "identity_error",
          "integrity_error", "accounting_error", "cost_unknown", "budget_exhausted", "host_io"}
LOCAL_GATES = ("terminated", "fresh_complete_artifacts", "identity_verified", "coordinates_verified",
               "finite_vectors", "signed_domain_replayed", "costs_verified", "budget_available",
               "remaining_cases_preregistered", "systemic_clearance_bound")


class ProtocolError(RuntimeError):
    """Execution must fail closed; not a measured physical failure."""


@dataclass(frozen=True)
class Policy:
    purpose: str
    evaluation_mode: str
    target_type: str
    expected_event: str | None = None
    allow_local_model_rejection: bool = False

    def __post_init__(self):
        if self.purpose not in PURPOSES or self.evaluation_mode not in MODES or self.target_type not in TARGETS:
            raise ProtocolError("unsupported purpose/mode/target; search and formal validation are not implemented")
        if type(self.allow_local_model_rejection) is not bool:
            raise ProtocolError("local continuation must be explicit bool")
        if self.target_type == "negative_control" and self.expected_event != "model_invalid":
            raise ProtocolError("only preregistered signed-domain negative controls are supported")
        if self.target_type == "measurement_control" and self.expected_event != "valid_pass":
            raise ProtocolError("measurement control requires valid measurement, not OTA performance")
        if self.target_type in {"ordinary_calibration", "required_positive"} and self.expected_event is not None:
            raise ProtocolError("ordinary samples have no fitted expected label")


@dataclass(frozen=True)
class Action:
    candidate: str                 # continue / stop
    session: str                   # continue / halt / await_review
    acceptance: str                # pending / check_pass / check_fail / no_physical_conclusion
    physical_feedback: bool


def decide(policy: Policy, event: str, gates: Mapping[str, bool] | None = None) -> Action:
    if event not in EVENTS:
        raise ProtocolError("unknown event")
    if event in {"valid_pass", "valid_hard_fail"}:
        if policy.target_type == "negative_control":
            return Action("stop", "halt", "check_fail", False)
        if policy.target_type == "measurement_control" and event != "valid_pass":
            return Action("stop", "halt", "check_fail", False)
        acceptance = "check_fail" if policy.target_type == "required_positive" and event == "valid_hard_fail" else "pending"
        stop = event == "valid_hard_fail" and policy.evaluation_mode == "hierarchical"
        return Action("stop" if stop else "continue", "continue", acceptance, True)
    if event == "model_invalid":
        reliable = gates is not None and all(gates.get(key) is True for key in LOCAL_GATES)
        if not reliable or not policy.allow_local_model_rejection:
            return Action("stop", "halt", "no_physical_conclusion", False)
        acceptance = ("check_pass" if policy.target_type == "negative_control" else
                      "check_fail" if policy.target_type in {"required_positive", "measurement_control"} else
                      "no_physical_conclusion")
        return Action("stop", "halt" if policy.target_type == "measurement_control" else "continue", acceptance, False)
    return Action("stop", "await_review" if event in {"host_io", "simulation_error", "timeout"} else "halt",
                  "no_physical_conclusion", False)


def contract() -> dict:
    """Enumerate every supported combination; these fields, not prose, determine actions."""
    table = []
    for purpose in sorted(PURPOSES):
        for mode in sorted(MODES):
            for target in sorted(TARGETS):
                expected = "model_invalid" if target == "negative_control" else "valid_pass" if target == "measurement_control" else None
                policy = Policy(purpose, mode, target, expected, True)
                for event in sorted(EVENTS):
                    for reliable in ([False, True] if event == "model_invalid" else [False]):
                        action = decide(policy, event, dict.fromkeys(LOCAL_GATES, reliable))
                        table.append({"purpose": purpose, "evaluation_mode": mode, "target_type": target,
                                      "event": event, "local_authorization_and_all_gates": reliable,
                                      **action.__dict__})
    return {"schema_version": VERSION, "status": "proposal_only", "real_execution_authorized": False,
            "historical_B1_outcome_unchanged": True, "physical_semantics_changed": False,
            "local_gates": list(LOCAL_GATES), "unknown_systemic_clearance": "halt",
            "automatic_retries": 0, "rows": table,
            "full_exact_requires": "all_15_corners_all_45_valid_measurements_no_skips",
            "partial_full_may_be_relabelled_hierarchical": False}
