"""Exercise the CLI boundary with real subprocesses and controlled outputs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
GRAPH = ROOT / "docs/evidence/IT-0001/sg/reference.json"
FIXTURE = ROOT / "docs/evidence/IT-0006/sg/fixture"
TASK = "AL/task/R00-transport"
STAMP = "2026-12-18T00:00:00.000Z"
DRIVER = Path(__file__).resolve().with_name("fake_codegraph.py")


class SuggestionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.arguments = ["dotnet", DLL, "suggest", ROOT / "START.MD", GRAPH, TASK, FIXTURE, "Send", STAMP,
                          sys.executable, DRIVER]
        self.task = next(t for t in json.loads(GRAPH.read_bytes())["records"] if t["id"] == TASK)

    def invoke(self, scenario, error=None):
        trace = self.directory / scenario
        result = subprocess.run(self.arguments, cwd=self.directory, capture_output=True, timeout=9,
                                env={**os.environ, "SG_SCENARIO": scenario, "SG_CALLS": str(trace)})
        if error:
            self.assertEqual(result.returncode, 1)
            self.assertIn(error, result.stderr.decode())
            self.assertFalse(trace.exists())
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        packet = json.loads(result.stdout)
        self.assertEqual(packet["task"], self.task)
        self.assertEqual(packet["task"]["status"], "PLANNED")
        self.assertEqual(packet["task"]["evidence"], [])
        self.assertEqual(packet["result"]["criteria"], ["AL/criterion/IPC-01"])
        self.assertNotIn("VERIFIED", result.stdout.decode())
        self.assertNotIn("PASS", result.stdout.decode())
        calls = trace.read_text().splitlines() if trace.exists() else []
        self.assertIn(calls, [["status", "query", "impact", "status"][:i] for i in range(5)]
                      + [["status", "query", "status"]])
        print(scenario, packet["result"]["impact"]["status"], " ".join(calls))
        return packet

    def test_match(self):
        packet = self.invoke("match")
        result = packet["result"]
        self.assertEqual(result["impact"]["status"], "MATCH")
        self.assertEqual([x["name"] for x in result["suggestedTests"]], ["RejectsOversize"])
        for node in result["impact"]["affected"]:
            text = (FIXTURE / node["filePath"]).read_text().splitlines()[node["startLine"] - 1]
            self.assertIn(node["name"], text)

    def test_no_candidates(self):
        for scenario, expected in {
            "missing": "NO_INDEX", "empty": "EMPTY", "ambiguous": "AMBIGUOUS", "stale": "STALE",
            "dirty": "STALE", "drift": "STALE", "wrong_symbol": "STALE", "rebuild": "PARTIAL",
            "limit": "TRUNCATED", "cut": "TRUNCATED", "warning": "PARTIAL", "crash": "TOOL_ERROR",
            "invalid": "INVALID_RESPONSE", "timeout": "TIMEOUT", "unsupported": "UNSUPPORTED",
            "overflow": "TRUNCATED",
            "pending": "PARTIAL", "wrong_file": "STALE",
            "fallback": "PARTIAL", "fallback_flag": "PARTIAL", "missing_flag": "INVALID_RESPONSE",
        }.items():
            with self.subTest(scenario=scenario):
                packet = self.invoke(scenario)
                self.assertEqual(packet["result"]["impact"]["status"], expected)
                self.assertEqual(packet["result"]["suggestedTests"], [])
                if scenario == "limit":
                    self.assertIn("truncated", packet["calls"][-1]["stderr"])
                if scenario == "crash":
                    self.assertEqual(packet["calls"][-1]["exitCode"], 7)

    def test_snapshot(self):
        source = self.directory / "START.MD"
        source.write_bytes((ROOT / "START.MD").read_bytes() + b" ")
        self.arguments[3] = source
        self.invoke("snapshot", error="Snapshot mismatch")

    def test_program(self):
        self.arguments[-2] = "python"
        self.invoke("relative", error="trusted absolute")
        self.arguments[-2] = self.directory / "missing.exe"
        packet = self.invoke("absent")
        self.assertEqual(packet["result"]["impact"]["status"], "TOOL_ERROR")


if __name__ == "__main__":
    DLL = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main(verbosity=2)
