"""Build and run SG checks on Windows x64, with no dependency on prior builds."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parents[1]


def no_index(dll, project, bundle):
    command = ["dotnet", dll, "suggest", ROOT / "START.MD", ROOT / "docs/evidence/IT-0001/sg/reference.json",
               "AL/task/R00-transport", project, "Send", "2026-12-18T00:00:00.000Z",
               bundle / "node.exe", bundle / "lib/dist/bin/codegraph.js"]
    result = subprocess.check_output(command, timeout=15)
    packet = json.loads(result)
    if (packet["result"]["impact"]["status"] != "NO_INDEX"
            or packet["result"]["suggestedTests"] or list(project.iterdir())):
        raise RuntimeError("Expected NO_INDEX and untouched directory")
    print("CodeGraph status: NO_INDEX, no files created")
    return result


def verify(base, save, bundle):
    subprocess.run(["dotnet", "build", TOOLS, "-c", "Release", "--artifacts-path", base], check=True)
    dll = base / "bin/SoftwareGraph/release/SoftwareGraph.dll"
    for script in ("verify.py", "verify_containment.py", "verify_suggestions.py", "verify_freshness.py",
                   "verify_resume.py", "verify_handoff.py", "verify_snapshot.py", "verify_preview.py",
                   "verify_reservations.py", "verify_conflicts.py", "verify_recursive.py"):
        command = [sys.executable, TOOLS / script, dll]
        if script == "verify_freshness.py" and save:
            command.extend(["--save", save])
        subprocess.run(command, check=True)
    project = base / "empty project"
    project.mkdir()
    result = no_index(dll, project, bundle)
    if save:
        (save / "no-index.json").write_bytes(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, help="new directory for observations")
    parser.add_argument("--bundle", type=Path, default=Path(os.environ["APPDATA"]) /
                        "npm/node_modules/@colbymchenry/codegraph/node_modules/@colbymchenry/codegraph-win32-x64")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        verify(Path(work), args.save, args.bundle.resolve(strict=True))
