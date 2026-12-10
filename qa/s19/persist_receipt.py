"""Candidate atomic receipt persistence; never grants scientific acceptance."""
import json
import os
import tempfile
from pathlib import Path
from native_receipt import receipt

def persist(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("conflicting immutable receipt")
        return
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".receipt-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError("conflicting immutable receipt")
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        os.unlink(tmp)

def self_test():
    with tempfile.TemporaryDirectory() as root:
        p = Path(root) / "receipt.json"
        persist(p, {"a": 1})
        persist(p, {"a": 1})
        try:
            persist(p, {"a": 2})
        except ValueError:
            pass
        else:
            raise AssertionError("conflicting receipt accepted")
        assert json.loads(p.read_text()) == {"a": 1}
        assert list(Path(root).iterdir()) == [p]
    print("Atomic immutable receipt checks passed")

if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    else:
        manifest, native, selected = [json.loads(Path(p).read_text()) for p in sys.argv[1:4]]
        persist(sys.argv[4], receipt(manifest, native, selected))
