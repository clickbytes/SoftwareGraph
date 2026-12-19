"""Black-box checks for SG01–03. Run after building the CLI outside the repository."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "docs/evidence/IT-0001/sg"
DOC = ROOT / "START.MD"
PIN = "6601389b9a0fac6db0d5fa9d48fdf13060e914d166232265425c3bf7876194a7"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def anchors(records):
    for record in records:
        yield record["source"]
        yield from record["items"]


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.copy = self.directory / DOC.name
        self.raw = DOC.read_bytes()
        self.assertEqual(sha(self.raw), PIN)
        self.copy.write_bytes(self.raw)

    def cli(self, *args, error=None, env=None):
        result = subprocess.run([shutil.which("dotnet"), DLL, *args], env=env,
                                cwd=self.directory, capture_output=True, timeout=30)
        diagnostic = result.stderr.decode("utf-8")
        self.assertEqual(result.returncode, 0 if error is None else 1, diagnostic)
        if error is not None:
            self.assertIn(error, diagnostic)
            self.assertEqual(result.stdout, b"")
        return result.stdout


class ImportTests(CliTests):
    def test_import(self):
        data = self.cli("import", self.copy)
        self.assertEqual(data, self.cli("import", self.copy))
        graph = json.loads(data)
        self.assertEqual(graph["snapshot"], PIN)
        records = graph["records"]
        stages = {f"AL/gate/R{i:02}" for i in range(12)}
        table = self.raw.split(b"### 14.2. ")[1].split(b"### 14.3. ")[0]
        codes = [line.split(b"|")[1].strip().decode() for line in table.splitlines()
                 if line.startswith(b"| ") and not line.startswith(b"| ID ")]
        self.assertEqual(len(codes), 27)
        criteria = {"AL/criterion/" + code for code in codes}
        self.assertCountEqual([r["id"] for r in records], stages | criteria)
        for record in records:
            self.assertEqual(record["evidence"], [])
            self.assertNotIn("requires", record)
            if record["id"] in stages:
                self.assertEqual(record["kind"], "Milestone")
                self.assertTrue(record["items"])
                self.assertEqual(record["source"]["item"], "exit")
            else:
                self.assertEqual(record["kind"], "AcceptanceCriterion")
                self.assertEqual(record["items"], [])

        locations = {}
        for source in anchors(records):
            fragment = self.raw[source["start"]:source["end"]]
            self.assertEqual(sha(fragment), source["sha256"])
            self.assertEqual(fragment.decode(), source["text"])
            key = source["section"], source["item"]
            self.assertNotIn(key, locations)
            locations[key] = source
        self.assertEqual(len(locations), 12 + 67 + 27)

        # The SG00 fixture is opened only after the two import processes have exited.
        reference = json.loads((FIXTURES / "reference.json").read_bytes())
        expected = [r["source"] for r in reference["records"]
                    if r["kind"] in {"Task", "Milestone", "AcceptanceCriterion"}]
        self.assertEqual(len(expected), 14)
        for source in expected:
            self.assertEqual(locations[source["section"], source["item"]], source)
        print(f"import sha256={sha(data)}, records={len(records)}, anchors={len(locations)}, "
              f"matched={len(expected)}, evidence=0")

    def test_line_shift_and_utf8(self):
        original = json.loads(self.cli("import", self.copy))
        prefix = "Łódź\r\n".encode()
        self.copy.write_bytes(prefix + self.raw)
        shifted = json.loads(self.cli("import", self.copy))
        self.assertEqual(shifted["snapshot"], sha(prefix + self.raw))
        for source in anchors(shifted["records"]):
            source["start"] -= len(prefix)
            source["end"] -= len(prefix)
        self.assertEqual(shifted["records"], original["records"])

    def test_malformed_markdown(self):
        row = next(s for s in self.raw.splitlines(True) if s.startswith(b"| SESS-01 |"))
        for bad, message in [
            (self.raw.replace(row, row + row), "Duplicate ID: AL/criterion/SESS-01"),
            (self.raw.replace(b"### R01 ", b"### R00 "), "Duplicate ID: AL/gate/R00"),
            (self.raw.replace(b"### R03 ", b"### ? "), "Missing stage: R03"),
            (self.raw.replace(b"**Exit gate:**", b"**?", 1), "Missing exit: R00"),
        ]:
            with self.subTest(message=message):
                self.copy.write_bytes(bad)
                self.cli("import", self.copy, error=message)

    def test_changed_criterion(self):
        original = json.loads(self.cli("import", self.copy))
        revised = self.raw.replace(b"| SESS-01 | ", b"| SESS-01 |!", 1)
        self.copy.write_bytes(revised)
        updated = json.loads(self.cli("import", self.copy))
        self.assertEqual(updated["snapshot"], sha(revised))
        before = {r["id"]: r for r in original["records"]}
        after = {r["id"]: r for r in updated["records"]}
        self.assertEqual(before.keys(), after.keys())
        self.assertEqual([k for k in before if before[k] != after[k]], ["AL/criterion/SESS-01"])

    def test_fences(self):
        baseline = json.loads(self.cli("import", self.copy))
        for marker in (b"`", b"~"):
            with self.subTest(marker=marker):
                block = (marker * 3 + b"text\n| GOV-01 | invented | test |\n"
                         + marker * 3 + b"\n")
                fake = (b"   " + marker * 4 + b"\n### 14.2. fake\n"
                        + marker * 3 + b"\n### R01 fake\n" + marker * 5 + b"\n")
                offset = self.raw.index(b"| GOV-01 |")
                updated = fake + self.raw[:offset] + block + self.raw[offset:]
                self.copy.write_bytes(updated)
                result = json.loads(self.cli("import", self.copy))
                for source in anchors(result["records"]):
                    delta = len(fake) + (len(block) if source["start"] >= offset + len(fake) else 0)
                    source["start"] -= delta
                    source["end"] -= delta
                self.assertEqual(result["records"], baseline["records"])

    def test_removed_criterion(self):
        row = next(s for s in self.raw.splitlines(True) if s.startswith(b"| GOV-01 |"))
        self.copy.write_bytes(self.raw.replace(row, b""))
        graph = json.loads(self.cli("import", self.copy))
        self.assertNotEqual(graph["snapshot"], PIN)
        criteria = [r["id"] for r in graph["records"] if r["kind"] == "AcceptanceCriterion"]
        self.assertEqual(len(criteria), 26)
        self.assertNotIn("AL/criterion/GOV-01", criteria)

    def test_annotations(self):
        valid = FIXTURES / "reference.json"
        self.cli("validate", self.copy, valid)
        self.cli("validate", self.copy, FIXTURES / "invalid.json",
                 error="Missing target: AL/test/R00-denied verifies AL/criterion/GOV-99")
        self.copy.write_bytes(self.raw + b"\n")
        self.cli("validate", self.copy, valid, error="Snapshot mismatch")


class PlanningTests(CliTests):
    baseline = "AL/task/R00-baseline"
    aot = "AL/task/R00-aot"
    conpty = "AL/task/R00-conpty"

    def setUp(self):
        super().setUp()
        self.graph = json.loads((FIXTURES / "reference.json").read_bytes())
        self.records = {r["id"]: r for r in self.graph["records"]}

    def plan(self, *done, error=None):
        fixture = self.directory / "fixture.json"
        fixture.write_text(json.dumps(self.graph), encoding="utf-8")
        flags = ["--done", *done] if done else []
        data = self.cli("plan", self.copy, fixture, *flags, error=error)
        if error is None:
            return json.loads(data)["plan"]

    def test_next(self):
        self.graph["records"].reverse()
        first = self.plan()
        self.assertEqual(first["next"], self.baseline)
        self.assertFalse(any(t["declaredDone"] for t in first["tasks"]))
        self.assertEqual(sum(bool(t["blockedBy"]) for t in first["tasks"]), 5)
        second = self.plan(self.baseline)
        self.assertEqual(second["next"], self.aot)
        self.assertEqual([t["id"] for t in second["tasks"] if not t["blockedBy"] and not t["declaredDone"]],
                         [self.aot, self.conpty])
        self.assertEqual(self.plan(self.baseline, self.aot)["next"], self.conpty)
        self.assertIsNone(self.plan(*(t["id"] for t in first["tasks"]))["next"])

    def test_blocked(self):
        self.records["AL/dependency/ModuleApps"]["status"] = "UNPINNED"
        result = self.plan()
        self.assertIsNone(result["next"])
        self.assertEqual(result["tasks"][0]["blockedBy"], ["AL/dependency/ModuleApps"])
        self.plan(self.baseline, error="Inconsistent completion")

    def test_plan_failures(self):
        self.plan("AL/task/unknown", error="Unknown completed task")
        self.plan(self.aot, error="Inconsistent completion")
        self.cli("plan", self.copy, FIXTURES / "invalid.json", error="AL/criterion/GOV-99")
        dependencies = self.records[self.baseline]["depends_on"]
        dependencies.append("AL/task/no-such-task")
        self.plan(error=f"Missing target: {self.baseline} depends_on AL/task/no-such-task")
        dependencies[-1] = self.aot
        self.plan(error=f"Cycle: {self.baseline} -> {self.aot} -> {self.baseline}")

    def test_bad_anchor(self):
        source = self.records[self.baseline]["source"]
        for field, value in [("section", "13/R22"), ("item", 98), ("heading", "### R22")]:
            with self.subTest(field=field):
                original = source[field]
                source[field] = value
                self.plan(error=f"Annotation mismatch: {self.baseline}")
                source[field] = original
        self.records["AL/criterion/GOV-01"]["id"] = "AL/criterion/GOV-04"
        self.plan(error="Annotation mismatch: AL/criterion/GOV-04")


class SourceContextTests(CliTests):
    def test_budget_and_sources(self):
        fixture = FIXTURES / "reference.json"
        packet = self.cli("context", self.copy, fixture)
        self.assertLessEqual(len(packet), 6000)
        self.assertEqual(self.cli("context", self.copy, fixture, str(len(packet))), packet)
        self.cli("context", self.copy, fixture, str(len(packet) - 1), error="Insufficient budget")
        self.cli("context", self.copy, fixture, "512", error="Insufficient budget")
        fragments = []
        for line in packet.splitlines()[3:]:
            if not line:
                continue
            if line.startswith(b"### "):
                self.assertIn(line, self.raw.splitlines())
                continue
            found = re.fullmatch(rb"\[(\d+),(\d+)\) (.*)", line)
            self.assertIsNotNone(found)
            start, end, text = found.groups()
            self.assertEqual(self.raw[int(start):int(end)], text)
            fragments.append(text)
        self.assertEqual(len(fragments), 19)
        self.assertEqual(len(set(fragments)), len(fragments))

    def test_annotation_isolation(self):
        fixture = FIXTURES / "reference.json"
        data = json.loads(fixture.read_bytes())
        for record in data["records"]:
            record["expect"] = "PRIVATE-ANNOTATION"
        candidate = self.directory / "fixture.json"
        candidate.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.cli("context", self.copy, fixture), self.cli("context", self.copy, candidate))


class SnapshotTests(CliTests):
    def setUp(self):
        super().setUp()
        self.environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.directory, check=True, env=self.environment,
                              capture_output=True, timeout=30).stdout.strip().decode("ascii")

    def test_blob(self):
        file_export = self.cli("import", self.copy)
        self.git("init", "--quiet", "repo")
        oid = self.git("-C", "repo", "hash-object", "-w", "--no-filters", self.copy)
        self.copy.write_bytes(self.raw.replace(b"\r\n", b"\n"))
        self.assertNotEqual(json.loads(self.cli("import", self.copy))["snapshot"], PIN)
        git_export = self.cli("import-git", "repo", oid, DOC.name, env=self.environment)
        self.assertEqual(git_export, file_export)
        self.assertEqual(json.loads(git_export)["snapshot"], PIN)
        print(f"Git blob={oid} -> {PIN}")
        self.cli("import-git", "repo", "HEAD", DOC.name, error="full Git object ID")
        self.cli("import-git", "repo", "0" * len(oid), DOC.name, error="Git blob unavailable",
                 env=self.environment)

    def test_missing_git(self):
        self.cli("import-git", "repo", "0" * 40, DOC.name, error="Unable to start Git",
                 env={**self.environment, "PATH": str(self.directory)})

    def test_rename(self):
        old = json.loads(self.cli("import", self.copy))
        renamed = self.directory / "Nowa nazwa.md"
        self.copy.rename(renamed)
        new = json.loads(self.cli("import", renamed))
        for source in anchors(new["records"]):
            self.assertEqual(source["path"], renamed.name)
            source["path"] = DOC.name
        self.assertEqual(new, old)


if __name__ == "__main__":
    DLL = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main(verbosity=2)
