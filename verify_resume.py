"""Independent workspace fixture. No access to project handoff material."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROBE = "spikes/AL.PtyProbe/"
NOTE = "brief.md"
TEXT = "Zażółć — fixture\n"


class ResumeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "root"
        (self.root / PROBE).mkdir(parents=True)
        self.manifest = self.root / "manifest.json"
        files = {"START.MD": "Spec", NOTE: TEXT, PROBE + "Guard.cs": "class Guard {}",
                 PROBE + "Probe.csproj": "<Project />", "test.json": "{}"}
        self.data = {"schema": 1, "iteration": "IT-0008", "task": "AL/task/R00-session", "note": NOTE,
                     "inputs": []}
        for name, text in files.items():
            body = text.encode("utf-8")
            (self.root / name).write_bytes(body)
            self.data["inputs"].append({"path": name, "sha256": hashlib.sha256(body).hexdigest()})

    def run_check(self, expected, manifest=None):
        self.manifest.write_bytes(json.dumps(self.data).encode())
        result = subprocess.run(["dotnet", DLL, "resume", self.root, manifest or self.manifest],
                                capture_output=True, timeout=10)
        if expected == "INVALID":
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertEqual(result.stdout, b"")
            return
        self.assertEqual(result.returncode, 0 if expected == "CURRENT" else 3, result.stderr)
        packet = json.loads(result.stdout)
        self.assertEqual(packet["status"], expected)
        self.assertEqual(packet["task"], self.data["task"])
        self.assertEqual(packet["iteration"], self.data["iteration"])
        if expected == "CURRENT":
            self.assertEqual(packet["brief"], TEXT)
            self.assertFalse(packet["differences"])
        else:
            self.assertNotIn("brief", packet)
            self.assertTrue(packet["differences"])
        return packet

    def test_current(self):
        self.run_check("CURRENT")
        subdir = self.root / PROBE / "nested"
        subdir.mkdir()
        (subdir / "Skip.cs").touch()
        self.data.update(iteration="IT-0102", task="New/task/more")
        self.run_check("CURRENT")
        self.data.update(task="invalid")
        self.run_check("INVALID")

    def test_changes(self):
        (self.root / NOTE).write_bytes(b"edited")
        diff = self.run_check("STALE")["differences"]
        self.assertEqual(diff, [{"path": NOTE, "reason": "changed"}])
        (self.root / "test.json").unlink()
        self.assertEqual(len(self.run_check("MISSING")["differences"]), 2)

    def test_new_source(self):
        for name in ("Added.CS", "Added.csproj"):
            (self.root / PROBE / name).touch()
        self.assertEqual({d["path"] for d in self.run_check("STALE")["differences"]},
                         {PROBE + "Added.CS", PROBE + "Added.csproj"})

    def test_validation(self):
        for index in (0, 1):
            item = self.data["inputs"].pop(index)
            self.run_check("INVALID")
            self.data["inputs"].insert(index, item)
        for name in ("START.MD", "start.md", "", "  ", "../outside", "a//b", "c:/file",
                     r"folder\file", "/root", "note:stream", "./relative", "NUL", "a/../file", "a./z"):
            with self.subTest(path=name):
                self.data["inputs"][-1]["path"] = name
                self.run_check("INVALID")
        self.data["inputs"][-1] = {"path": "test.json", "sha256": "AB" * 32}
        self.run_check("INVALID")

    def test_limits(self):
        (self.root / NOTE).write_bytes(b"x" * 262145)
        self.run_check("INVALID")
        self.data["iteration"] = "x" * 1048577
        self.run_check("INVALID")

    def test_outside_manifest(self):
        outside = self.base / "manifest.json"
        outside.write_bytes(json.dumps(self.data).encode())
        self.run_check("INVALID", outside)

    @unittest.skipUnless(os.name == "nt", "Windows link count check")
    def test_hardlink(self):
        os.link(self.root / NOTE, self.base / "outside")
        self.run_check("INVALID")

    def test_linked_directory(self):
        directory = self.base / "external"
        directory.mkdir()
        (directory / "test.json").write_bytes(b"{}")
        alias = self.root / "link"
        if os.name == "nt":
            subprocess.run(["pwsh.exe", "-NoProfile", "-Command",
                            "New-Item -ItemType Junction -Path ./link -Target (Resolve-Path ../external).Path | Out-Null"],
                           cwd=self.root, check=True, timeout=10)
            self.addCleanup(alias.rmdir)
        else:
            alias.symlink_to(directory, target_is_directory=True)
        self.data["inputs"][-1]["path"] = "link/test.json"
        self.run_check("INVALID")


if __name__ == "__main__":
    DLL = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main(verbosity=2)
