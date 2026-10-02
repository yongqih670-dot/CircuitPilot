"""A.1 accounting contract. Protocol errors are never physical evidence."""

from math import isfinite
from typing import Any, Mapping, Protocol


class AccountingProtocolError(RuntimeError):
    """Halt execution; do not turn malformed charges into a scored result."""


def count(value: Any, name: str = "process_calls") -> int:
    if type(value) is not int or value < 0:
        raise AccountingProtocolError(f"{name} must be a nonnegative integer (not bool)")
    return value


def seconds(value: Any, name: str = "process_seconds") -> float:
    try:
        acceptable = type(value) in (int, float) and isfinite(value) and value >= 0
    except OverflowError:
        acceptable = False
    if not acceptable:
        raise AccountingProtocolError(f"{name} must be a finite nonnegative number")
    return float(value)


class AccountingAuthority(Protocol):
    def halt(self, reason: str) -> None: ...
    def assert_source_kind(self, source_kind: str) -> None: ...
    def verify_records(self, records: list[Mapping[str, Any]], parameter_hash: str,
                       candidate_hash: str) -> None: ...


def charges(record: Mapping[str, Any]) -> tuple[int, float]:
    if "process_calls" not in record or "process_seconds" not in record:
        raise AccountingProtocolError("explicit process_calls and process_seconds required")
    calls, elapsed = count(record["process_calls"]), seconds(record["process_seconds"])
    if record.get("process_status") == "not_started":
        if calls != 0 or elapsed != 0:
            raise AccountingProtocolError("not_started must have zero actual charges")
    elif calls < 1:
        raise AccountingProtocolError("started/failed attempt must charge a process")
    return calls, elapsed


def validate_records(records: list[Mapping[str, Any]], *, source_kind: str,
                     parameter_hash: str, candidate_hash: str,
                     authority: AccountingAuthority | None = None) -> tuple[int, float]:
    try:
        values = [charges(record) for record in records]
        if source_kind == "real_ngspice":
            if authority is None:
                raise AccountingProtocolError("real evidence requires persistent ledger authority")
            authority.assert_source_kind(source_kind)
            authority.verify_records(records, parameter_hash, candidate_hash)
    except AccountingProtocolError as exc:
        if authority is not None: authority.halt(f"accounting_protocol_error: {exc}")
        raise
    total = sum(value[1] for value in values)
    if not isfinite(total):
        if authority is not None: authority.halt("accounting_protocol_error: accumulated charge overflow")
        raise AccountingProtocolError("accumulated charge overflow")
    return sum(value[0] for value in values), total
