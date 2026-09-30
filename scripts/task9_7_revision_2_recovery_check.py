"""No-simulation, byte-level and component-level recovery-template checks."""

from __future__ import annotations

from pathlib import Path
import re

from task9_7_revision_2_check import REV, check_netlist, elements

RECOVERY = REV / "recovery"
OLD = REV / "branch_current_splitter.cir.in"
NEW = RECOVERY / "branch_current_splitter_gtail.cir.in"
NODE = re.compile(r"\bgt\b")


def check_template_equivalence() -> None:
    old = OLD.read_text(encoding="utf-8")
    new = NEW.read_text(encoding="utf-8")
    if NODE.sub("gtail", old) != new:
        raise ValueError("recovery template changes more than the gt node name")
    old_elements = elements(old)
    new_elements = elements(new)
    if set(old_elements) != set(new_elements):
        raise ValueError("component inventory changed")
    for name in old_elements:
        prior = old_elements[name]
        current = new_elements[name]
        if tuple("gt" if value == "gtail" else value for value in current) != prior:
            raise ValueError(f"component D/G/S/B, geometry or excitation changed: {name}")
    for name in ("XMT", "VGT"):
        if "gtail" not in new_elements[name]:
            raise ValueError(f"expected renamed node absent from {name}")


def check_rendered_splitter(netlist: str, *, vdd_v: float, temperature_c: float,
                            expected_includes: tuple[str, str, str]) -> None:
    check_template_equivalence()
    if not re.search(r"\bgtail\b", netlist):
        raise ValueError("rendered renamed node absent")
    normalized = re.sub(r"\bgtail\b", "gt", netlist)
    check_netlist("splitter", normalized, vdd_v=vdd_v,
                  temperature_c=temperature_c, expected_includes=expected_includes)
    if (elements(netlist)["XMT"][2] != "gtail" or
            elements(netlist)["VGT"][1] != "gtail"):
        raise ValueError("renamed gate source and device disconnected")


def localization_netlist(original_rendered: str, *, vdd_v: float,
                         temperature_c: float,
                         expected_includes: tuple[str, str, str]) -> str:
    check_netlist("splitter", original_rendered, vdd_v=vdd_v,
                  temperature_c=temperature_c, expected_includes=expected_includes)
    target = " v(gt) v(s1)"
    if original_rendered.count(target) != 1:
        raise ValueError("ambiguous gt output expression")
    localized = original_rendered.replace(target, " v(s1)")
    if localized.replace(" v(s1)", target, 1) != original_rendered:
        raise ValueError("localization changed more than output expression")
    if elements(localized) != elements(original_rendered):
        raise ValueError("localization changed electrical connections")
    return localized
