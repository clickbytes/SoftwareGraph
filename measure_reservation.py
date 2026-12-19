"""Measure how much of a lease has elapsed upon observing a successful reserve."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter_ns


def populate(root, count):
    store = root / ".sg-reservations"
    store.mkdir()
    for i in range(count):
        task = f"AL/task/closed-{i}"
        name = sha256(task.encode()).hexdigest() + ".json"
        data = dict(schema=1, task=task, owner="fixture", version=1,
                    startedUtc="2025-01-01T00:00:00+00:00",
                    expiresUtc="2025-01-01T00:01:00+00:00",
                    completedUtc="2025-01-01T00:00:01+00:00",
                    sha256=sha256(b"done").hexdigest(), writeFiles=["historical.txt"])
        (store / name).write_text(json.dumps(data), encoding="utf-8")


def reserve(root, cli, label, trial):
    task = f"AL/task/{label}-{trial}"
    path = f"{label}-{trial}.txt"
    start = perf_counter_ns()
    run = subprocess.run(["dotnet", cli, "reserve", root, task, "trial", "0", "1",
                          "--writes", path], timeout=30, check=True, capture_output=True)
    observed = datetime.now(timezone.utc)
    total = (perf_counter_ns() - start) / 1e6
    reply = json.loads(run.stdout)
    record = reply["reservation"]
    if (reply["status"] != "ACTIVE" or record["task"] != task or record["writeFiles"] != [path]
            or record["version"] != 1 or run.stderr):
        raise ValueError("Unexpected reservation result")
    age = (observed - datetime.fromisoformat(record["startedUtc"])).total_seconds() * 1000
    return dict(variant=label, trial=trial, elapsedMs=total, ageMs=age)


def compare(paths):
    results = dict(builds={name:sha256(p.read_bytes()).hexdigest() for name,p in paths.items()}, sets=[])
    for count in (0, 100, 1000):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            populate(root, count)
            samples = []
            for trial in range(3):
                for label in (("after","before") if trial % 2 else ("before","after")):
                    samples.append(reserve(root, paths[label], label, trial))
            summary = {k:{f:median(s[f] for s in samples if s["variant"] == k)
                       for f in ("elapsedMs","ageMs")} for k in paths}
            results["sets"].append(dict(history=count, samples=samples, medians=summary))
    return results


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("measure_reservation.py BEFORE_DLL AFTER_DLL")
    print(json.dumps(compare(dict(zip(("before","after"), map(Path, sys.argv[1:])))), indent=2))
