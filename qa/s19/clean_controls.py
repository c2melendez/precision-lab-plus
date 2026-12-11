"""Verify the exact clean-control inventory for the S19 cursor candidate."""
import hashlib
import json
import xml.etree.ElementTree as ET

EXPECTED_COUNT = 27
EXPECTED_IDENTITIES_SHA256 = "f337b6f88bdf15840b60245b33ff82f164603c0451e365eb93c031f8f97c80ac"


def verify_clean_controls(junit: bytes) -> str:
    root = ET.fromstring(junit)
    suites = list(root.iter("testsuite"))
    if len(suites) != 1:
        raise ValueError("Expected one clean-control suite")
    suite = suites[0]
    if suite.get("tests") != str(EXPECTED_COUNT):
        raise ValueError("Wrong clean-control summary count")
    if any(suite.get(name) != "0" for name in ("failures", "errors", "skipped")):
        raise ValueError("Nonzero or missing clean-control summary status")

    cases = suite.findall("testcase")
    if len(cases) != EXPECTED_COUNT or len(list(root.iter("testcase"))) != len(cases):
        raise ValueError("Wrong number of clean controls")
    identities = []
    for case in cases:
        classname, name = case.get("classname"), case.get("name")
        if not classname or not name:
            raise ValueError("Missing clean-control identity")
        if any(node.tag in {"failure", "error", "skipped"} for node in case):
            raise ValueError("Clean control failed, errored or was skipped")
        identities.append((classname, name))

    if len(set(identities)) != EXPECTED_COUNT:
        raise ValueError("Duplicate clean-control identity")
    canonical = json.dumps(sorted(identities), ensure_ascii=True, separators=(",", ":")) + "\n"
    digest = hashlib.sha256(canonical.encode("ascii")).hexdigest()
    if digest != EXPECTED_IDENTITIES_SHA256:
        raise ValueError("Wrong clean-control identities")
    return digest
