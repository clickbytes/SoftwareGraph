"""Exercise freshness on two new runs, or replay IT-0004 with its original DLL."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CAPTURES = ROOT / "docs/evidence/IT-0004"
HISTORY = CAPTURES / "sg/runs.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def publish_probe(base):
    pwsh = shutil.which("pwsh.exe")
    if not pwsh:
        raise RuntimeError("PowerShell 7 x64 required on PATH")
    project = ROOT / "spikes/AL.PtyProbe"
    artifacts = base / "artifacts"
    subprocess.run(["dotnet", "publish", project, "-c", "Release", "--no-self-contained",
                    "--artifacts-path", artifacts], check=True, timeout=180)
    probe = artifacts / "publish/AL.PtyProbe/release_win-x64/AL.PtyProbe.exe"
    return probe.resolve(strict=True), pwsh


def collect(base, adapter):
    probe, pwsh = publish_probe(base)
    binary = probe.with_suffix(".dll")
    code = digest(binary.read_bytes())
    reports = base / "al"
    reports.mkdir()
    entries = []
    for number in (1, 2):
        report = reports / f"containment-{number:02}.json"
        with report.open("xb") as stream:
            subprocess.run([probe, "--containment", pwsh], check=True, stdout=stream, timeout=60, cwd=base)
        data = subprocess.check_output(["dotnet", adapter, "containment", ROOT / "START.MD", report], timeout=10)
        entry = json.loads(data)
        if entry["inputs"]["probeSha256"].lower() != code or entry["reportSha256"] != digest(report.read_bytes()):
            raise RuntimeError("Probe or report digest mismatch")
        entries.append(entry)
    if entries[0]["reportSha256"] == entries[1]["reportSha256"]:
        raise RuntimeError("Expected distinct runs")
    history = base / "runs.json"
    history.write_bytes((json.dumps(entries, indent=2) + "\n").encode())
    return binary, history


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.source = base / "START.MD"
        self.history = base / "runs.json"
        self.report = base / "containment-01.json"
        self.code = base / "probe.bin"
        self.source.write_bytes((ROOT / "START.MD").read_bytes())
        self.history.write_bytes(HISTORY.read_bytes())
        self.report.write_bytes((CAPTURES / "al" / self.report.name).read_bytes())
        self.code.write_bytes(PROBE.read_bytes())

    def check(self, status, difference=None):
        original = self.history.read_bytes() if self.history.exists() else None
        command = ["dotnet", DLL, "freshness", self.source, self.history, self.report, self.code]
        result = subprocess.run(command, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0 if status == "CURRENT" else 3, result.stderr)
        view = json.loads(result.stdout)
        self.assertEqual(view["status"], status)
        self.assertEqual(view["differences"], [difference] if difference else [])
        self.assertEqual(original, self.history.read_bytes() if self.history.exists() else None)
        self.assertNotIn(b"PASS", result.stdout)
        self.assertNotIn(b"VERIFIED", result.stdout)
        return view

    def test_controls(self):
        for number in (1, 2):
            self.report = self.report.with_name(f"containment-{number:02}.json")
            self.report.write_bytes((CAPTURES / "al" / self.report.name).read_bytes())
            view = self.check("CURRENT")
            self.assertEqual(view["historical"], view["current"])
            self.assertEqual(view["current"]["codeSha256"], digest(self.code.read_bytes()))

    def test_criterion(self):
        raw = self.source.read_bytes()
        self.source.write_bytes(raw.replace(b"| GOV-02 | ", b"| GOV-02 | new "))
        self.check("STALE", "criterion")
        self.source.write_bytes(raw.replace(b"| GOV-02 |", b"| GOV-99 |"))
        self.check("STALE", "criterion")
        self.source.write_bytes(b"\n" + raw)
        view = self.check("CURRENT")
        self.assertNotEqual(view["current"]["snapshot"], view["historical"]["snapshot"])

    def test_evidence(self):
        self.report.write_bytes(self.report.read_bytes() + b"\n")
        self.check("STALE", "report")
        self.report.unlink()
        self.check("MISSING", "report")

    def test_code(self):
        self.code.write_bytes(self.code.read_bytes() + b"\x00")
        self.check("STALE", "code")
        self.code.unlink()
        self.check("MISSING", "code")

    def test_history(self):
        records = json.loads(self.history.read_bytes())
        records[0]["trials"][0]["status"] = "FAIL"
        self.history.write_text(json.dumps(records), encoding="utf-8")
        self.check("UNCONFIRMED", "observations")
        records[0]["trials"] = []
        self.history.write_text(json.dumps(records), encoding="utf-8")
        self.check("NO_HISTORY", "history")
        self.history.unlink()
        self.check("NO_HISTORY", "history")

    def test_suggestion_is_not_a_test(self):
        suggestion = ROOT / "docs/evidence/IT-0006/sg/simulated-match.json"
        packet = json.loads(suggestion.read_bytes())
        self.assertTrue(packet["result"]["suggestedTests"])
        self.report.write_bytes(suggestion.read_bytes())
        self.check("STALE", "report")
        self.history.write_text(json.dumps([packet]), encoding="utf-8")
        self.check("NO_HISTORY", "history")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("historical_probe", type=Path, nargs="?")
    mode.add_argument("--save", type=Path, help="copy fresh reports and history to a new directory")
    args = parser.parse_args()
    DLL = args.adapter.resolve(strict=True)
    with tempfile.TemporaryDirectory() as work:
        if args.historical_probe:
            PROBE = args.historical_probe.resolve(strict=True)
        else:
            CAPTURES = Path(work)
            PROBE, HISTORY = collect(CAPTURES, DLL)
            if args.save:
                args.save.mkdir(parents=True, exist_ok=False)
                shutil.copytree(CAPTURES / "al", args.save / "al")
                shutil.copyfile(HISTORY, args.save / "runs.json")
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(FreshnessTests)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        raise SystemExit(0 if result.wasSuccessful() else 1)
