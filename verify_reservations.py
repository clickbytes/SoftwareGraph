"""Exercise IT-0010 local reservations with independent .NET processes on Windows."""
import _winapi
from contextlib import contextmanager, ExitStack
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

CLI = Path(sys.argv.pop(1)).resolve(strict=True)
TASK = "AL/task/R00-transport"
OTHER = "AL/task/R00-session"
WORKERS = 8


@contextmanager
def hold_writer(store):
    store.mkdir(exist_ok=True)
    lock = store / "writer.lock"
    lock.touch()
    # GENERIC_READ, exclusive sharing, OPEN_EXISTING.
    handle = _winapi.CreateFile(str(lock), 0x80000000, 0, 0, 3, 0, 0)
    try:
        yield
    finally:
        _winapi.CloseHandle(handle)


class ReservationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.proof = self.root / "result.txt"
        self.proof.write_bytes(b"private-evidence")

    @property
    def store(self):
        return self.root / ".sg-reservations"

    def state(self):
        return {p.name: p.read_bytes() for p in self.store.glob("*.json")}

    def start(self, args):
        return subprocess.Popen(["dotnet", CLI, args[0], self.root, *args[1:]],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def finish(self, process, codes):
        try:
            out, err = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise
        self.assertIn(process.returncode, codes, (out, err))
        self.assertNotIn(b"private-evidence", out + err)
        if process.returncode == 1:
            self.assertFalse(out)
            self.assertTrue(err)
            return
        self.assertFalse(err)
        value = json.loads(out)
        self.assertEqual(value["refusal"] is None, process.returncode == 0)
        return value

    def cli(self, *args, code=0):
        before = self.state()
        with self.start(args) as p:
            response = self.finish(p, [code])
        if code != 0 or args[0] == "reservation":
            self.assertEqual(before, self.state())
        return response

    def race(self, requests, refusal):
        with ExitStack() as stack:
            with hold_writer(self.store):
                children = [stack.enter_context(self.start(args)) for args in requests]
                time.sleep(0.35)
                self.assertEqual(len(children), WORKERS)
                self.assertTrue(all(child.poll() is None for child in children))
            responses = [self.finish(child, [0, 3]) for child in children]
        self.assertCountEqual([v["refusal"] for v in responses], [None] + [refusal] * (WORKERS - 1))
        winner = next(i for i, v in enumerate(responses) if v["refusal"] is None)
        current = self.cli("reservation", TASK)["reservation"]
        self.assertTrue(all(v["reservation"] == current for v in responses))
        self.assertEqual([json.loads(data) for data in self.state().values()], [current])
        print(f"{requests[0][0]} v{current['version']} 1/{WORKERS} winner {winner}, "
              f"owner {current['owner']}, refusals {WORKERS-1} {refusal}", flush=True)
        return winner, current

    def compete(self, expected):
        requests = [("reserve", TASK, f"worker-{i}", str(expected), "60") for i in range(WORKERS)]
        winner, current = self.race(requests, "VERSION")
        self.assertEqual(current["version"], expected + 1)
        self.assertEqual(current["owner"], requests[winner][2])
        return current["owner"]

    def test_races(self):
        for i in range(3):
            self.root = self.proof.parent / str(i)
            self.root.mkdir()
            self.assertEqual(self.cli("reservation", TASK)["status"], "AVAILABLE")
            self.assertFalse(self.store.exists())
            self.compete(0)
            self.assertEqual(self.cli("reserve", OTHER, "other", "0", "60")["status"], "ACTIVE")

    def test_expiry_takeover_and_publication(self):
        claim = self.cli("reserve", TASK, "original", "0", "2")
        expiry = datetime.fromisoformat(claim["reservation"]["expiresUtc"]).timestamp()
        self.assertEqual(self.cli("reserve", TASK, "other", "1", "60", code=3)["refusal"], "UNAVAILABLE")
        self.assertEqual(self.cli("complete", TASK, "other", "1", self.proof.name, code=3)["refusal"], "OWNER")
        stale = ("complete", TASK, "original", "1", self.proof.name)
        before = self.state()
        with ExitStack() as stack:
            with hold_writer(self.store):
                waiting = stack.enter_context(self.start(stale))
                time.sleep(0.3)
                self.assertIsNone(waiting.poll())
                self.assertLess(time.time(), expiry)
                time.sleep(expiry - time.time() + 0.05)
            self.assertEqual(self.finish(waiting, [3])["status"], "EXPIRED")
        self.assertEqual(before, self.state())
        self.assertEqual(self.cli(*stale, code=3)["status"], "EXPIRED")
        owner = self.compete(1)
        self.assertEqual(self.cli(*stale, code=3)["refusal"], "VERSION")
        self.assertEqual(self.cli("complete", TASK, owner, "1", self.proof.name, code=3)["refusal"], "VERSION")
        self.assertEqual(self.cli("complete", TASK, "original", "2", self.proof.name, code=3)["refusal"], "OWNER")
        requests = []
        for i in range(WORKERS):
            file = self.root / f"{i}.txt"
            file.write_bytes(self.proof.read_bytes() + bytes([i]))
            requests.append(("complete", TASK, owner, "2", file.name))
        winner, record = self.race(requests, "UNAVAILABLE")
        expected = hashlib.sha256((self.root / requests[winner][-1]).read_bytes()).hexdigest()
        self.assertEqual(record["sha256"], expected)
        self.assertEqual(self.cli(*requests[winner], code=3)["status"], "COMPLETED")
        self.assertEqual(self.cli("reserve", TASK, "next", "2", "1", code=3)["status"], "COMPLETED")

    def test_invalid_inputs(self):
        for args in (("../bad", "one", "0", "1"), (TASK, "x/y", "0", "1"),
                     (TASK, "one", "-1", "1"), (TASK, "one", "0", "0"), (TASK, "one", "0", "86401")):
            self.cli("reserve", *args, code=1)
        self.assertFalse(self.store.exists())
        self.cli("reserve", TASK, "one", "0", "60")
        alias = self.root / "alias.txt"
        alias.hardlink_to(self.proof)
        for file in ("../outside", str(self.proof), "missing", self.proof.name, alias.name,
                     ".sg-reservations/writer.lock"):
            self.cli("complete", TASK, "one", "1", file, code=1)
        alias.unlink()
        self.assertEqual(self.cli("complete", TASK, "one", "1", self.proof.name)["status"], "COMPLETED")

    def test_same_owner_new_generation(self):
        def wait_until_expired(claim):
            expiry = datetime.fromisoformat(claim["reservation"]["expiresUtc"]).timestamp()
            time.sleep(max(0, expiry - time.time() + 0.05))

        wait_until_expired(self.cli("reserve", TASK, "one", "0", "1"))
        claim = self.cli("reserve", TASK, "one", "1", "2")
        stale = self.cli("complete", TASK, "one", "1", self.proof.name, code=3)
        self.assertEqual((stale["status"], stale["refusal"]), ("ACTIVE", "VERSION"))
        self.cli("complete", TASK, "one", "2", self.proof.name)
        wait_until_expired(claim)
        self.assertEqual(self.cli("reserve", TASK, "two", "2", "1", code=3)["status"], "COMPLETED")

    def test_damaged_record(self):
        record = self.cli("reserve", TASK, "one", "0", "60")["reservation"]
        path = next(self.store.glob("*.json"))
        for changes in (dict(task=OTHER), dict(schema=2), dict(sha256="0"*64), dict(owner=None),
                        dict(version=0), dict(expiresUtc=record["startedUtc"]), dict(unexpected=True)):
            path.write_text(json.dumps(record | changes))
            self.cli("reserve", TASK, "two", "1", "60", code=1)
            self.cli("complete", TASK, "one", "1", self.proof.name, code=1)
        path.write_text("{")
        self.cli("reserve", TASK, "two", "0", "60", code=1)
        path.write_text(json.dumps(record))
        (self.root / "alias").hardlink_to(path)
        self.cli("complete", TASK, "one", "1", self.proof.name, code=1)

    def test_junction(self):
        target = self.root / "target"
        target.mkdir()
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", self.store, target],
                       check=True, capture_output=True)
        self.cli("reserve", TASK, "one", "0", "60", code=1)
        self.assertFalse(list(target.iterdir()))


if __name__ == "__main__":
    unittest.main()
