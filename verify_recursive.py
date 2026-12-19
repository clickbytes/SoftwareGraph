"""Verify recursive source scopes against a built SoftwareGraph CLI."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


CLI = Path(sys.argv.pop(1)).resolve(strict=True)


class RecursiveScopeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "workspace"
        self.watch = dict(folder="src", extensions=[".cs", ".csproj"], recursive=True)
        self.put("START.MD", "start")
        self.put("brief.md", "brief")
        self.put("src/Main.cs", "root")
        self.write_scope()

    def put(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def write_json(self, name, document):
        self.put(name, json.dumps(document))

    def write_scope(self, *additional):
        self.write_json("scope.json", dict(
            schema=1, iteration="IT-0010B", task="AL/task/scope", note="brief.md",
            include=[], watch=[self.watch, *additional],
        ))

    def run_cli(self, command, *args, exit_code=0):
        proc = subprocess.run(
            ["dotnet", CLI, command, self.root, *args],
            cwd=self.root, capture_output=True, timeout=15,
        )
        self.assertEqual(proc.returncode, exit_code, (proc.stdout, proc.stderr))
        if exit_code == 1:
            self.assertFalse(proc.stdout)
            self.assertTrue(proc.stderr)
            return proc.stderr.decode(errors="replace")
        return json.loads(proc.stdout)

    def snapshot(self):
        manifest = self.run_cli("snapshot", "scope.json")
        self.write_json("manifest.json", manifest)
        return manifest

    def check_resume(self, status, differences=()):
        view = self.run_cli("resume", "manifest.json", exit_code=0 if status == "CURRENT" else 3)
        self.assertEqual(view["status"], status)
        self.assertCountEqual(
            [(entry["path"], entry["reason"]) for entry in view["differences"]], differences,
        )
        self.assertEqual("brief" in view, status == "CURRENT")

    def directory_alias(self, name):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "Outside.cs").write_text("outside", encoding="utf-8")
        link = self.root / name
        if os.name == "nt":
            subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)],
                capture_output=True, check=True, timeout=10,
            )
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.addCleanup(link.rmdir if os.name == "nt" else link.unlink)

    def test_single_diagnostic_for_new_overlap(self):
        self.put("src/Module/Original.py", "pass")
        self.write_scope(dict(folder="src/Module", extensions=[".py", ".cs"]))
        self.snapshot()
        self.put("src/Module/Added.cs", "class Added {}")
        self.check_resume("STALE", [("src/Module/Added.cs", "added")])
        self.run_cli("snapshot", "scope.json", exit_code=1)

    def test_new_modules_and_mixed_drift(self):
        self.snapshot()
        module = "src/Feature/Module"
        project = f"{module}/Feature.csproj"
        source = f"{module}/Nested/Worker.CS"
        self.put(project, "project")
        self.put(source, "source")
        self.check_resume("STALE", [(project, "added"), (source, "added")])
        self.snapshot()
        (self.root / source).unlink()
        self.put(project, "changed")
        self.check_resume("MISSING", [(project, "changed"), (source, "missing")])

    def test_removed_watch_root(self):
        self.snapshot()
        shutil.rmtree(self.root / "src")
        self.check_resume("MISSING", [("src/Main.cs", "missing")])

    def test_generated_sources_ignored_at_every_depth(self):
        self.put("src/BIN/Debug/A.cs", "generated")
        self.put("src/Module/oBj/Debug/B.csproj", "generated")
        manifest = self.snapshot()
        self.assertEqual(
            [row["path"] for row in manifest["inputs"]],
            ["START.MD", "brief.md", "scope.json", "src/Main.cs"],
        )
        self.put("src/Module/bin/temp/C.cs", "generated")
        self.put("src/obj/D.cs", "generated")
        self.check_resume("CURRENT")

    def test_generated_directory_alias_is_ignored(self):
        self.snapshot()
        self.directory_alias("src/obj")
        self.check_resume("CURRENT")
        self.snapshot()

    def test_source_directory_alias_is_rejected(self):
        self.snapshot()
        self.directory_alias("src/Outside")
        self.assertIn("Links are not accepted", self.run_cli("snapshot", "scope.json", exit_code=1))
        self.assertIn("Links are not accepted", self.run_cli("resume", "manifest.json", exit_code=1))

    @unittest.skipUnless(os.name == "nt", "Windows CLI verifies file link count")
    def test_hardlinked_source_is_rejected_at_capture(self):
        outside = self.root.parent / "External.cs"
        outside.write_text("external", encoding="utf-8")
        nested = self.root / "src" / "Nested"
        nested.mkdir()
        os.link(outside, nested / "Alias.cs")
        self.assertIn("single file link", self.run_cli("snapshot", "scope.json", exit_code=1))

    def test_overlapping_watch_cannot_capture_same_input_twice(self):
        self.put("src/Module/Worker.cs", "source")
        self.write_scope(dict(folder="src/Module", extensions=[".cs"]))
        self.assertIn("Ambiguous scope", self.run_cli("snapshot", "scope.json", exit_code=1))

    def test_explicit_and_watched_path_cannot_be_captured_twice(self):
        scope_path = self.root / "scope.json"
        spec = json.loads(scope_path.read_text(encoding="utf-8"))
        spec["include"] = ["src/Main.cs"]
        self.write_json("scope.json", spec)
        self.assertIn("Ambiguous scope", self.run_cli("snapshot", "scope.json", exit_code=1))

    def test_recursive_flag_must_match_captured_scope(self):
        manifest = self.snapshot()
        for value in (False, None, "true"):
            with self.subTest(value=value):
                manifest["watch"][0]["recursive"] = value
                self.write_json("manifest.json", manifest)
                self.run_cli("resume", "manifest.json", exit_code=1)
                self.run_cli("publish", "store", "manifest.json", "none", exit_code=1)

    def test_manifest_cannot_add_excluded_generated_input(self):
        self.put("src/Module/bin/Generated.cs", "generated")
        manifest = self.snapshot()
        path = "src/Module/bin/Generated.cs"
        manifest["inputs"].append(dict(
            path=path, sha256=hashlib.sha256((self.root / path).read_bytes()).hexdigest(),
        ))
        self.write_json("manifest.json", manifest)
        self.run_cli("resume", "manifest.json", exit_code=1)
        self.run_cli("publish", "store", "manifest.json", "none", exit_code=1)

    def test_default_scope_serializes_without_recursive_flag(self):
        del self.watch["recursive"]
        self.write_scope()
        manifest = self.snapshot()
        self.assertNotIn("recursive", manifest["watch"][0])

    def test_serialized_legacy_scope_defaults_to_direct_only(self):
        del self.watch["recursive"]
        self.write_scope()
        manifest = self.snapshot()
        manifest["watch"][0].pop("recursive", None)
        self.write_json("manifest.json", manifest)
        self.put("src/NewModule/Worker.cs", "nested")
        self.check_resume("CURRENT")
        version = self.run_cli("publish", "store", "manifest.json", "none")["version"]
        self.assertEqual(self.run_cli("handoff", "store")["version"], version)
        self.put("src/Direct.CS", "direct")
        self.check_resume("STALE", [("src/Direct.CS", "added")])


if __name__ == "__main__":
    unittest.main()
