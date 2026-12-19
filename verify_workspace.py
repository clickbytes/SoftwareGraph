"""Replay a trusted AL handoff in a disposable copy, leaving the original untouched."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def require(condition, label):
    if not condition:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def copy_inputs(source, root):
    store = source / "docs/handoffs"
    target = root / "docs/handoffs"
    target.mkdir(parents=True)
    pointer = (store / "current.json").read_bytes()
    version = json.loads(pointer)["version"]
    current = version
    chain = []
    while current:
        require(len(current) == 64 and all(c in "0123456789abcdef" for c in current)
                and current not in chain, "Invalid revision")
        name = current + ".json"
        data = (store / name).read_bytes()
        record = json.loads(data)
        require(record["head"]["version"] == current, "Header")
        if not chain:
            manifest = json.loads(base64.b64decode(record["manifest"], validate=True))
        (target / name).write_bytes(data)
        chain.append(current)
        current = record["head"]["previous"]
    require(len(chain) > 1, "This exercise needs a predecessor")
    (target / "current.json").write_bytes(pointer)
    for item in manifest["inputs"]:
        relative = Path(item["path"])
        require(not relative.anchor and ".." not in relative.parts and ":" not in item["path"], "Input name")
        src = (source / relative).resolve(strict=True)
        require(src.is_relative_to(source), "Outside workspace")
        dst = root / relative
        dst.parent.mkdir(parents=True, exist_ok=True)
        raw = src.read_bytes()
        require(digest(raw) == item["sha256"], "Stale source: " + item["path"])
        with dst.open("xb") as stream:
            stream.write(raw)
    return manifest, chain


def exercise(dll, source, root):
    manifest, chain = copy_inputs(source, root)
    store = root / "docs/handoffs"
    statuses = []

    def invoke(verb, *args, code=0):
        proc = subprocess.run(["dotnet", dll, verb, root, *args], capture_output=True, timeout=30)
        require(proc.returncode == code, (verb, code, proc.returncode, proc.stderr[:160]))
        if code == 1:
            require(not proc.stdout and proc.stderr, "Unsafe error output")
            return
        return json.loads(proc.stdout)

    def check(expected):
        value = invoke("handoff", store, code=0 if expected == "CURRENT" else 3)
        require(value["status"] == expected and value["version"] == chain[0], expected)
        require(bool(value.get("brief")) == (expected == "CURRENT"), "Brief visibility")
        statuses.append(expected)

    check("CURRENT")
    previous = store / (chain[1] + ".json")
    staged = previous.with_suffix(".held")
    previous.rename(staged)
    invoke("handoff", store, code=1)
    staged.rename(previous)
    check("CURRENT")

    recursive = any(w["folder"] == "src" and w.get("recursive") for w in manifest["watch"])
    expected = "STALE" if recursive else "CURRENT"
    for folder in ("src", "tools/SoftwareGraph"):
        nested = root / folder / "ScopeFixture"
        nested.mkdir()
        for generated in ("bin","obj"):
            child = nested / generated
            child.mkdir()
            (child / "Generated.cs").write_text("// generated")
        check("CURRENT")
        added = nested / "New.cs"
        added.write_text("// synthetic change")
        check(expected)
        added.unlink()
        check("CURRENT")
    # Use the recorded project path for both the original and grouped AL layout.
    candidates = [item["path"] for item in manifest["inputs"]
                  if item["path"].startswith("src/") and item["path"].endswith("/AL.Runtime/Program.cs")]
    require(len(candidates) == 1, "Expected one runtime entry point")
    path = candidates[0]
    source_file = root / path
    staged = source_file.with_suffix(".held")
    source_file.rename(staged)
    check("MISSING")
    staged.rename(source_file)
    check("CURRENT")

    if recursive:
        claim = ["worker", "0", "120", "--writes"]
        invoke("reserve", "AL/task/a", *claim, path)
        result = invoke("reserve", "AL/task/b", *claim, path.upper(), code=3)
        require(result["refusal"] == "WRITE_CONFLICT", "Shared file")
        invoke("reserve", "AL/task/b", *claim, "tools/SoftwareGraph/Program.cs")
        check("CURRENT")
        invoke("complete", "AL/task/a", "worker", "1", path)
        invoke("reserve", "AL/task/c", *claim, path)
        check("CURRENT")
    return dict(iteration=manifest["iteration"], version=chain[0], revisions=len(chain),
                inputs=len(manifest["inputs"]), dll=digest(dll.read_bytes()), statuses=statuses,
                missingPredecessor="refused", recursive=recursive, reservations=recursive)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("verify_workspace.py SOFTWAREGRAPH_DLL TRUSTED_CURRENT_AL_ROOT")
    with tempfile.TemporaryDirectory() as work:
        result = exercise(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True), Path(work))
        print(json.dumps(result, indent=2))
