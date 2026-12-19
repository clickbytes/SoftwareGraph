"""Check the two IT-0004 captures and altered copies, printing only evidence for real runs."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
AL = ROOT / "docs/evidence/IT-0004/al"


class ContainmentTests(unittest.TestCase):
    def check_run(self, code, *paths):
        result = subprocess.run(["dotnet", DLL, "containment", ROOT / "START.MD", *paths],
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, code, result.stderr)
        return json.loads(result.stdout)

    def test_not_run(self):
        evidence = self.check_run(3)
        self.assertIsNone(evidence["reportSha256"])
        self.assertEqual([t["status"] for t in evidence["trials"]], ["NOT RUN", "NOT RUN"])

    def test_observed(self):
        evidence = []
        for n in (1, 2):
            path = AL / f"containment-{n:02}.json"
            run = self.check_run(0, path)
            self.assertEqual(run["reportSha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(run["criterion"], "AL/criterion/GOV-02")
            self.assertEqual([t["status"] for t in run["trials"]], ["PASS", "PASS"])
            evidence.append(run)
        self.assertNotEqual(evidence[0]["reportSha256"], evidence[1]["reportSha256"])
        print(json.dumps(evidence, indent=2))

    def test_counterexamples(self):
        raw = (AL / "containment-01.json").read_bytes()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "mutated.json"
            for branch, key, value in [
                ("negative", "assignmentSucceeded", True),
                ("negative", "assignmentError", 0),
                ("negative", "markerCreated", True),
                ("negative", "resumed", True),
                ("negative", "activeAfter", 1),
                ("negative", "commandSha256", "0" * 64),
                ("negative", "rootExitCode", None),
                ("positive", "childMember", False),
                ("positive", "workAcknowledged", False),
                ("positive", "markerCreated", False),
            ]:
                with self.subTest(branch=branch, key=key):
                    data = json.loads(raw)
                    data[branch][key] = value
                    path.write_text(json.dumps(data), encoding="utf-8")
                    negative = self.check_run(1, path)["trials"][1]
                    self.assertEqual(negative["status"], "FAIL")
                    self.assertTrue(negative["problems"])

            data = json.loads(raw)
            del data["negative"]
            path.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(self.check_run(3, path)["trials"][1]["status"], "NOT RUN")


if __name__ == "__main__":
    DLL = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main(verbosity=2)
