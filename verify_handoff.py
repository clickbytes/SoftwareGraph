"""Versioned publication tests. All manifests, stores, and links live in temporary workspaces."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parent


def sha(data):
    return hashlib.sha256(data).hexdigest()


def revision(manifest, previous):
    digest = sha(manifest.read_bytes())
    version = sha(f"SG04/1\n{digest}\n{previous or 'none'}\n".encode())
    return {"version": version, "previous": previous, "manifestSha256": digest}


def write_json(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False) + "\n").encode())


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "workspace with spaces"
        self.root.mkdir()
        self.store = self.root / "versions"
        self.pointer = self.store / "current.json"
        self.start = self.root / "START.MD"
        self.start.write_bytes(b"synthetic spec\r\n")
        self.first = self.candidate("one")
        self.second = self.candidate("two")

    def candidate(self, label):
        note = self.root / f"{label}.md"
        note.write_bytes(f"Zażółć {label}.\r\n".encode())
        path = self.root / f"{label}.json"
        data = {"schema": 1, "iteration": "IT-0008B", "task": "AL/task/R00-session",
                "note": note.name, "inputs": [{"path": p.name, "sha256": sha(p.read_bytes())}
                                              for p in (self.start, note)]}
        write_json(path, data)
        return path

    def execute(self, operation, *args, store=None):
        return subprocess.run(["dotnet", DLL, operation, self.root, store or self.store, *args],
                              cwd=self.base, capture_output=True, timeout=15)

    def invoke(self, operation, *args, code=0, store=None):
        result = self.execute(operation, *args, store=store)
        self.assertEqual(result.returncode, code, (result.stderr, result.stdout))
        if code == 1:
            self.assertFalse(result.stdout)
            self.assertTrue(result.stderr)
            return
        data = json.loads(result.stdout)
        if code:
            self.assertNotIn("brief", data)
        return data

    def publish(self, candidate, previous=None):
        receipt = self.invoke("publish", candidate, previous or "none")
        expected = revision(candidate, previous)
        self.assertEqual(receipt["status"], "PUBLISHED")
        self.assertEqual(json.loads(self.pointer.read_bytes()), expected)
        for key in expected:
            self.assertEqual(receipt[key], expected[key])
        path = self.store / (expected["version"] + ".json")
        blob = json.loads(path.read_bytes())
        self.assertEqual(blob["head"], expected)
        self.assertEqual(base64.b64decode(blob["manifest"]), candidate.read_bytes())
        self.assertEqual(base64.b64decode(blob["note"]), candidate.with_suffix(".md").read_bytes())
        return expected["version"]

    def test_select_and_validate_separately(self):
        self.assertEqual(self.invoke("handoff", code=3)["status"], "NO_POINTER")
        self.assertFalse(self.store.exists())
        old = self.publish(self.first)
        original = (self.store / (old + ".json")).read_bytes()
        new = self.publish(self.second, old)
        self.assertEqual((self.store / (old + ".json")).read_bytes(), original)
        self.assertEqual(self.invoke("handoff")["version"], new)
        view = self.invoke("handoff", old)
        self.assertEqual((view["status"], view["selection"], view["inputStatus"]),
                         ("HISTORICAL", "HISTORICAL", "CURRENT"))
        self.assertEqual(view["brief"], "Zażółć one.\r\n")
        self.assertEqual(self.invoke("handoff", "0" * 64, code=3)["status"], "NOT_PUBLISHED")
        self.assertEqual(self.invoke("publish", self.first, "none", code=4)["status"], "CONFLICT")
        self.assertEqual(self.invoke("handoff")["version"], new)
        self.first.with_suffix(".md").write_bytes(b"changed")
        old_view = self.invoke("handoff", old, code=3)
        self.assertEqual((old_view["selection"], old_view["inputStatus"]), ("HISTORICAL", "STALE"))
        self.assertEqual(self.invoke("handoff")["version"], new)

    def test_changed_and_missing(self):
        old = self.publish(self.first)
        before = self.pointer.read_bytes()
        self.start.write_bytes(b"changed")
        self.assertEqual(self.invoke("handoff", code=3)["status"], "STALE")
        self.assertEqual(self.invoke("publish", self.second, old, code=3)["status"], "STALE")
        self.start.unlink()
        self.assertEqual(self.invoke("handoff", code=3)["status"], "MISSING")
        self.assertEqual(self.invoke("publish", self.second, old, code=3)["status"], "MISSING")
        self.assertEqual(self.pointer.read_bytes(), before)

    def test_return_to_same_content(self):
        first = self.publish(self.first)
        second = self.publish(self.second, first)
        third = self.publish(self.first, second)
        self.assertNotEqual(first, third)
        self.invoke("publish", self.second, first, code=4)
        self.first.unlink()
        self.assertEqual(self.invoke("handoff")["version"], third)
        self.assertEqual(self.invoke("handoff", first)["status"], "HISTORICAL")

    def test_damage(self):
        old = self.publish(self.first)
        current = self.publish(self.second, old)
        before = self.pointer.read_bytes()
        for key in ("version", "manifestSha256", "previous"):
            with self.subTest(field=key):
                record = json.loads(before)
                record[key] = "0" * 64
                write_json(self.pointer, record)
                self.invoke("handoff", code=1)
                self.invoke("publish", self.first, current, code=1)
                self.assertEqual(json.loads(self.pointer.read_bytes()), record)
        self.pointer.write_bytes(before)
        path = self.store / (old + ".json")
        item = json.loads(path.read_bytes())
        item["note"] = "QQ=="
        write_json(path, item)
        self.invoke("handoff", code=1)
        path.unlink()
        self.invoke("handoff", code=1)
        self.invoke("publish", self.first, current, code=1)
        self.assertEqual(self.pointer.read_bytes(), before)

    def test_lost_pointer(self):
        old = self.publish(self.first)
        self.publish(self.second, old)
        self.pointer.unlink()
        self.assertEqual(self.invoke("handoff", code=3)["status"], "NO_POINTER")
        self.invoke("publish", self.first, "none", code=1)
        self.assertFalse(self.pointer.exists())

    def test_conflicting_archive_never_replaced(self):
        old = self.publish(self.first)
        before = self.pointer.read_bytes()
        conflict = self.store / (revision(self.second, old)["version"] + ".json")
        foreign = (self.store / (old + ".json")).read_bytes()
        conflict.write_bytes(foreign)
        self.invoke("publish", self.second, old, code=1)
        self.assertEqual(self.pointer.read_bytes(), before)
        self.assertEqual(conflict.read_bytes(), foreign)
        self.assertEqual(self.invoke("handoff")["version"], old)

    def test_two_writers(self):
        old = self.publish(self.first)
        with ThreadPoolExecutor(max_workers=2) as pool:
            for index in range(5):
                candidates = [self.candidate(f"writer-{index}-{side}") for side in "ab"]
                jobs = [pool.submit(self.execute, "publish", path, old) for path in candidates]
                results = [job.result() for job in jobs]
                statuses = [result.returncode for result in results]
                self.assertCountEqual(statuses, [0, 4], results)
                winner = candidates[statuses.index(0)]
                expected = revision(winner, old)
                loser = json.loads(results[statuses.index(4)].stdout)
                self.assertEqual(loser["status"], "CONFLICT")
                self.assertEqual(loser["actual"], expected["version"])
                self.assertEqual(json.loads(self.pointer.read_bytes()), expected)
                self.assertEqual(self.invoke("handoff")["brief"], winner.with_suffix(".md").read_bytes().decode())
                print("race", index, winner.stem, old, "->", expected["version"])
                old = expected["version"]
        self.assertEqual(len(list(self.store.glob("*.json"))), 7)

    def test_interruption(self):
        artifacts = self.base / "fault-build"
        subprocess.run(["dotnet", "build", TOOLS, "-c", "Release", "--artifacts-path", artifacts,
                        "-p:DefineConstants=HANDOFF_CRASH_TEST"], check=True, stdout=subprocess.PIPE, timeout=120)
        fault = artifacts / "bin/SoftwareGraph/release/SoftwareGraph.dll"
        self.interrupt(fault, self.first, "none")
        self.assertEqual(self.invoke("handoff", code=3)["status"], "NO_POINTER")
        old = self.publish(self.first)
        before = self.pointer.read_bytes()
        self.interrupt(fault, self.second, old)
        self.assertEqual(self.pointer.read_bytes(), before)
        self.assertEqual(self.invoke("handoff")["version"], old)
        new = revision(self.second, old)["version"]
        self.assertEqual(self.invoke("handoff", new, code=3)["status"], "NOT_PUBLISHED")
        self.assertEqual(self.publish(self.second, old), new)
        print("interrupted writer: bootstrap retry, old pointer intact, unreachable archive, retry", new)

    def interrupt(self, fault, candidate, old):
        command = ["dotnet", fault, "publish", self.root, self.store, candidate, old]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as writer:
            with ThreadPoolExecutor(max_workers=1) as pool:
                try:
                    signal = pool.submit(writer.stderr.readline)
                    self.assertEqual(signal.result(timeout=10).strip(), b"HEAD_STAGED")
                    if old == "none":
                        self.assertEqual(self.invoke("handoff", code=3)["status"], "NO_POINTER")
                    else:
                        self.assertEqual(self.invoke("handoff")["version"], old)
                finally:
                    writer.kill()
                    writer.wait(timeout=10)

    def test_paths(self):
        self.invoke("publish", self.first, "none", store=self.base / "outside", code=1)
        self.assertFalse((self.base / "outside").exists())
        previous = self.publish(self.first)
        before = self.pointer.read_bytes()
        self.invoke("handoff", "../one", code=1)
        self.invoke("publish", self.second, "../one", code=1)
        other = self.base / "external.json"
        other.write_bytes(self.second.read_bytes())
        self.invoke("publish", other, previous, code=1)
        for path in ("../one.md", "C:/bad", "one.md:stream", "versions/current.json"):
            candidate = json.loads(self.first.read_bytes())
            candidate["note"] = candidate["inputs"][1]["path"] = path
            write_json(self.second, candidate)
            self.invoke("publish", self.second, previous, code=1)
        self.assertEqual(self.pointer.read_bytes(), before)

    def test_links(self):
        outside = self.base / "outside"
        outside.mkdir()
        if os.name == "nt":
            subprocess.run(["pwsh.exe", "-NoProfile", "-Command",
                            "New-Item -ItemType Junction -Path ./versions -Target (Resolve-Path ../outside).Path | Out-Null"],
                           cwd=self.root, check=True, timeout=10)
            self.addCleanup(self.store.rmdir)
        else:
            self.store.symlink_to(outside, target_is_directory=True)
        self.invoke("publish", self.first, "none", code=1)
        self.invoke("handoff", code=1)
        self.assertFalse(list(outside.iterdir()))

    @unittest.skipUnless(os.name == "nt", "Windows hard-link validation")
    def test_pointer_hardlink(self):
        old = self.publish(self.first)
        outside = self.base / "other.json"
        os.link(self.pointer, outside)
        before = outside.read_bytes()
        self.invoke("handoff", code=1)
        self.invoke("publish", self.second, old, code=1)
        self.assertEqual(outside.read_bytes(), before)


if __name__ == "__main__":
    DLL = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main(verbosity=2)
