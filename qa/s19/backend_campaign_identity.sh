#!/usr/bin/env bash
set -euo pipefail

checkout_dir=$1
output=$2
mkdir -p "$output"
cd "$checkout_dir"
git rev-parse HEAD > "$output/checkout.txt"
git rev-parse HEAD:backend > "$output/backend-tree.txt"
(
    cd backend
    sha256sum pyproject.toml requirements.txt requirements-qa.txt
) > "$output/config.sha256"
python -m pip freeze | LC_ALL=C sort > "$output/environment.txt"
python --version > "$output/python-version.txt"
python - "$output" <<'PY'
import hashlib
import json
import sys
from importlib.metadata import version
from pathlib import Path

root = Path(sys.argv[1])
def digest(name):
    return hashlib.sha256((root / name).read_bytes()).hexdigest()

identity = {
    "checkout": (root / "checkout.txt").read_text().strip(),
    "backend_tree": (root / "backend-tree.txt").read_text().strip(),
    "python_version": (root / "python-version.txt").read_text().strip(),
    "config_sha256": digest("config.sha256"),
    "environment_sha256": digest("environment.txt"),
    "mutmut_version": version("mutmut"),
}
(root / "provenance.json").write_text(json.dumps(identity, sort_keys=True) + "\n")
PY
