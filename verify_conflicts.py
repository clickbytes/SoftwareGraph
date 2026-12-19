"""Verify Windows write-scope reservations across independent CLI processes."""

from contextlib import ExitStack
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from verify_reservations import CLI, hold_writer


class WriteScopeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = self.root / ".sg-reservations"
        (self.root / "source").mkdir()
        (self.root / "source" / "Existing.cs").write_text("unchanged", encoding="utf-8")
        (self.root / "result.log").write_text("result", encoding="utf-8")

    def state(self):
        return {p.name: p.read_bytes() for p in self.store.glob("*.json")}

    def command(self, operation, task, *args):
        return ["dotnet", CLI, operation, self.root, f"AL/task/{task}", *args]

    def claim(self, task, *paths, owner="worker", version="0", seconds="60"):
        options = ["--writes", *paths] if paths else []
        return self.command("reserve", task, owner, version, seconds, *options)

    def response(self, code, out, err, expected):
        self.assertIn(code, expected, (out, err))
        if code == 1:
            self.assertFalse(out)
            self.assertTrue(err)
            return None
        self.assertFalse(err)
        reply = json.loads(out)
        self.assertEqual(reply["refusal"] is None, code == 0)
        return reply

    def call(self, cmd, code=0):
        before = self.state()
        result = subprocess.run(cmd, capture_output=True, timeout=10)
        reply = self.response(result.returncode, result.stdout, result.stderr, [code])
        if code != 0:
            self.assertEqual(self.state(), before)
        return reply

    def race(self, commands):
        replies = []
        with ExitStack() as stack:
            with hold_writer(self.store):
                children = [stack.enter_context(subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)) for cmd in commands]
                time.sleep(0.35)
                self.assertTrue(all(child.poll() is None for child in children))
            for child in children:
                try:
                    out, err = child.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.communicate()
                    raise
                replies.append(self.response(child.returncode, out, err, [0, 3]))
        return replies

    def test_overlapping_different_tasks_and_disjoint_tasks(self):
        shared = ["SOURCE/existing.cs", "source/Existing.cs"]
        paths = [[shared[i % 2], f"source/private-{i}.cs"] for i in range(8)]
        replies = self.race([self.claim(f"task-{i}", *scope) for i, scope in enumerate(paths)])
        self.assertCountEqual([v["refusal"] for v in replies], [None] + ["WRITE_CONFLICT"] * 7)
        winner = next(i for i, reply in enumerate(replies) if reply["refusal"] is None)
        record = replies[winner]["reservation"]
        self.assertEqual([json.loads(data) for data in self.state().values()], [record])
        self.assertEqual(record["writeFiles"], paths[winner])

        loser = f"task-{(winner + 1) % len(paths)}"
        self.assertEqual(self.call(self.command("reservation", loser))["status"], "AVAILABLE")
        commands = [self.claim(loser, "source/one.cs"), self.claim("another", "source/two.cs")]
        self.assertEqual([r["status"] for r in self.race(commands)], ["ACTIVE", "ACTIVE"])
        self.assertEqual(len(self.state()), 3)
        self.assertEqual((self.root / "source" / "Existing.cs").read_text(), "unchanged")
        self.assertFalse((self.root / "source" / "one.cs").exists())

    def test_expiry_completion_and_owner_aba(self):
        file = "source/planned.cs"
        first = self.call(self.claim("a", file, seconds="3"))["reservation"]
        self.assertEqual(self.call(self.claim("b", file, owner="worker"), code=3)["refusal"],
                         "WRITE_CONFLICT")
        expiry = datetime.fromisoformat(first["expiresUtc"]).timestamp()
        time.sleep(max(0, expiry - time.time() + 0.05))
        self.call(self.claim("b", file))
        self.assertEqual(self.call(self.claim("a", file, version="1"), code=3)["refusal"],
                         "WRITE_CONFLICT")
        self.call(self.command("complete", "b", "worker", "1", "result.log"))
        took_over = self.call(self.claim("a", file, version="1"))
        self.assertEqual(took_over["reservation"]["version"], 2)
        stale = self.call(self.command("complete", "a", "worker", "1", "result.log"), code=3)
        self.assertEqual((stale["status"], stale["refusal"]), ("ACTIVE", "VERSION"))
        self.call(self.command("complete", "a", "worker", "2", "result.log"))
        self.call(self.claim("c", file))

    def test_unsafe_paths_and_legacy_shape(self):
        alias = self.root / "source" / "Alias.cs"
        alias.hardlink_to(self.root / "source" / "Existing.cs")
        target = self.root / "target"
        target.mkdir()
        link = self.root / "link"
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", link, target],
                       check=True, capture_output=True)
        for paths in [("../escape",), ("source//file",), ("source/./file",), ("source/CON.txt",),
                      ("source\\Existing.cs",), ("source/Existing.cs:ads",), ("missing/child.cs",),
                      ("source",), ("link/new.cs",), ("source/Alias.cs",), ("bin/file",),
                      (".sg-reservations/writer.lock",), ("source/new.cs", "SOURCE/NEW.CS")]:
            with self.subTest(paths=paths):
                self.call(self.claim("a", *paths), code=1)
        legacy = self.call(self.claim("legacy"))["reservation"]
        self.assertNotIn("writeFiles", legacy)
        self.call(self.claim("a", "source/new.cs", "root file.txt"))

    def test_clock_error_blocks_only_overlap(self):
        file = "source/planned.cs"
        self.call(self.claim("a", file))
        path = next(self.store.glob("*.json"))
        record = json.loads(path.read_bytes())
        for field in ("startedUtc", "expiresUtc"):
            record[field] = (datetime.fromisoformat(record[field]) + timedelta(days=1)).isoformat()
        path.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.call(self.command("reservation", "a"))["status"], "CLOCK_ERROR")
        self.call(self.claim("b", "source/another.cs"))
        self.assertEqual(self.call(self.claim("c", file, "source/third.cs"), code=3)["refusal"],
                         "WRITE_CONFLICT")
        self.assertEqual(self.call(self.command("reservation", "c"))["status"], "AVAILABLE")

    def test_misplaced_record_blocks_scoped_claim(self):
        self.call(self.claim("a", "source/one.cs"))
        record = next(self.store.glob("*.json"))
        record.rename(self.store / ("0" * 64 + ".json"))
        self.call(self.claim("b", "source/two.cs"), code=1)


if __name__ == "__main__":
    unittest.main()
