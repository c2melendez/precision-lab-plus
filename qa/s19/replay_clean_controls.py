"""Compare the original summary check and the exact reader on one authentic ZIP."""
import hashlib
import json
import os
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from clean_controls import verify_clean_controls

SOURCE_SHA256 = "eab591ac53b5ab1517e205e1353427cd5128cd6147107e2e05c4cbaea313df77"


def original_accepts(junit):
    (suite,) = ET.fromstring(junit).iter("testsuite")
    return suite.get("tests") == "27" and all(
        suite.get(key) == "0" for key in ("errors", "failures", "skipped")
    )


def inspect(archive: Path, output: Path) -> None:
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("Unexpected source ZIP digest")
    with zipfile.ZipFile(archive) as bundle:
        if bundle.testzip() is not None:
            raise ValueError("Source ZIP CRC failure")
        xml = bundle.read("clean.xml")
        provenance = json.loads(bundle.read("provenance.json"))
    if provenance["checkout"] != "52d731d338b39f1524f8de30b6da6011a15d9b30":
        raise ValueError("Unexpected source checkout")
    controls = verify_clean_controls(xml)
    if not original_accepts(xml):
        raise ValueError("Original sample must pass both readers")

    negatives = []
    for change in ("missing", "duplicate", "foreign", "failure", "error", "skipped"):
        tree = ET.fromstring(xml)
        (suite,) = tree.iter("testsuite")
        first, second, *_ = suite.findall("testcase")
        if change == "missing":
            suite.remove(first)
        elif change == "duplicate":
            first.attrib.update(second.attrib)
        elif change == "foreign":
            first.set("name", "different-unique-control")
        else:
            ET.SubElement(first, change)
        sample = ET.tostring(tree)
        if not original_accepts(sample):
            raise ValueError(f"{change}: fixture changed the original summary contract")
        try:
            verify_clean_controls(sample)
        except ValueError as exc:
            negatives.append({"case": change, "previous": "accept", "candidate": "reject", "reason": str(exc)})
        else:
            raise ValueError(f"{change}: candidate accepted invalid evidence")

    output.write_text(json.dumps({
        "authority": "VERIFIER_VALIDATION_ONLY",
        "scientific_acceptance": "NOT_ADJUDICATED",
        "workflow_checkout": os.environ.get("GITHUB_SHA"),
        "run": os.environ.get("GITHUB_RUN_ID"),
        "attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "source_run": 48637174623,
        "source_artifact": 16451144895,
        "source_sha256": SOURCE_SHA256,
        "source_checkout": provenance["checkout"],
        "expected_clean_identities_sha256": controls,
        "authentic_controls": "accepted_by_both",
        "negative_controls": negatives,
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    inspect(Path(sys.argv[1]), Path(sys.argv[2]))
