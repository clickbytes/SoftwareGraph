"""SG04. Multi-directory scope, compatibility, drift and history."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import subprocess
import sys

CLI = Path(sys.argv.pop(1)).resolve(strict=True)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spec = dict(schema=1, iteration="IT-0008C", task="AL/task/R00-session", note="note.md",
                         include=["notes/log.txt"], watch=[dict(folder="app", extensions=[".cs", ".csproj"]),
                                                           dict(folder="proof", extensions=[".py"])])
        for name in ("START.MD", "note.md", "notes/log.txt", "app/Main.cs", "proof/check.py"):
            self.put(name, name)
        self.put("scope.json", json.dumps(self.spec))

    def put(self, name, value):
        file = self.root/name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(value, encoding="utf-8")

    def cli(self, op, *args, code=0):
        p = subprocess.run(["dotnet", CLI, op, self.root, *args], cwd=self.root, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        if code==1:
            self.assertFalse(p.stdout)
            self.assertTrue(p.stderr)
            return
        return json.loads(p.stdout)

    def test_v1_scope(self):
        paths = ["START.MD","note.md","app/Main.cs","proof/check.py"]
        entries = [dict(path=p,sha256=hashlib.sha256((self.root/p).read_bytes()).hexdigest()) for p in paths]
        data = dict(schema=1, inputs=entries, note="note.md", iteration="IT-0008", task="AL/task/R00-session")
        self.put("v1.json", json.dumps(data))
        self.put("app/Added.cs","new")
        self.assertEqual(self.cli("resume","v1.json")["status"],"CURRENT")
        self.put("spikes/AL.PtyProbe/Added.cs","new")
        self.assertEqual(self.cli("resume","v1.json",code=3)["status"],"STALE")

    def capture(self):
        data = self.cli("snapshot","scope.json")
        self.put("manifest.json", json.dumps(data))
        return data

    def test_exact_bytes(self):
        cmd = ["dotnet",CLI,"snapshot",self.root,"scope.json"]
        a,b = [subprocess.check_output(cmd,cwd=self.root, timeout=10) for _ in range(2)]
        self.assertEqual(a,b)
        data = json.loads(a)
        self.assertEqual(data["schema"], 2)
        paths = ["START.MD","app/Main.cs","note.md","notes/log.txt","proof/check.py","scope.json"]
        self.assertEqual(data["inputs"],[dict(path=p,sha256=hashlib.sha256((self.root/p).read_bytes()).hexdigest()) for p in paths])

    def test_direct_only(self):
        self.capture()
        self.put("app/deeper/Other.cs","out of scope")
        self.put("app/Other.txt","out of scope")
        self.put("spikes/AL.PtyProbe/Other.cs","v1 only")
        self.assertEqual(self.cli("resume","manifest.json")["brief"],"note.md")
        self.put("app/new.CS","1")
        self.put("proof/new.py","2")
        view=self.cli("resume","manifest.json",code=3)
        self.assertEqual(view["differences"],[dict(path=n,reason="added") for n in ("app/new.CS","proof/new.py")])
        self.assertNotIn("brief",view)

    def test_recursive_opt_in_and_replay(self):
        self.spec["watch"][0]["recursive"] = True
        self.put("scope.json", json.dumps(self.spec))
        self.put("app/nested/Deep.cs", "included")
        self.put("app/bin/generated.cs", "ignored")
        self.put("app/obj/generated.cs", "ignored")
        data = self.capture()
        self.assertIn("app/nested/Deep.cs", [row["path"] for row in data["inputs"]])
        self.assertNotIn("app/bin/generated.cs", [row["path"] for row in data["inputs"]])
        self.assertEqual(self.cli("resume", "manifest.json")["status"], "CURRENT")
        self.put("app/nested/New.cs", "new")
        view = self.cli("resume", "manifest.json", code=3)
        self.assertEqual(view["differences"], [dict(path="app/nested/New.cs", reason="added")])

    def test_mixed_drift(self):
        self.capture()
        self.put("scope.json","{}")
        self.put("proof/check.py","changed")
        (self.root/"app/Main.cs").unlink()
        (self.root/"app").rmdir()
        view=self.cli("resume","manifest.json",code=3)
        self.assertEqual(view["status"],"MISSING")
        self.assertEqual({d["path"]:d["reason"] for d in view["differences"]},
                         {"app/Main.cs":"missing","proof/check.py":"changed","scope.json":"changed"})
        self.assertNotIn("brief",view)

    def test_publish_history(self):
        self.capture()
        v1=self.cli("publish","store","manifest.json","none")["version"]
        self.put("proof/new.py","x")
        self.assertNotIn("brief",self.cli("handoff","store",code=3))
        self.assertEqual(self.cli("publish","store","manifest.json",v1,code=3)["status"],"STALE")
        self.capture()
        v2=self.cli("publish","store","manifest.json",v1)["version"]
        self.assertEqual(self.cli("publish","store","manifest.json",v1,code=4)["actual"],v2)
        previous=self.cli("handoff","store",v1,code=3)
        self.assertEqual((previous["selection"], previous["inputStatus"]),("HISTORICAL","STALE"))
        self.assertNotIn("brief",previous)
        self.assertEqual(self.cli("handoff","store")["version"],v2)

    def test_bad_spec(self):
        for delta in [dict(schema=9),dict(include=None),dict(include=["START.MD"]),
                      dict(include=["APP/Main.cs"]),dict(note="scope.json"),dict(note="../file"),
                      dict(extra="x"),dict(task="bad"),dict(iteration="invalid")]:
            with self.subTest(delta=delta):
                self.put("scope.json",json.dumps(self.spec|delta))
                self.cli("snapshot","scope.json",code=1)

    def test_bad_watch(self):
        valid=self.spec["watch"][0]
        for watch in [[],[None],[valid, valid|dict(folder="APP")],[valid|dict(folder="../app")],
                      [valid|dict(folder="missing")],[valid|dict(folder="proof")],
                      *[[valid|dict(extensions=x)] for x in ([],["cs"],[".*"],[".cs",".CS"],[None],None)]]:
            with self.subTest(watch=watch):
                self.put("scope.json",json.dumps(self.spec|dict(watch=watch)))
                self.cli("snapshot","scope.json",code=1)

    def test_malformed_manifest(self):
        good=self.capture()
        for delta in [dict(watch=None),dict(watch=[]),dict(schema=1),
                      dict(watch=[dict(folder="unused",extensions=[".cs"])])]:
            self.put("manifest.json",json.dumps(good|delta))
            self.cli("resume","manifest.json",code=1)

    def test_invalid_note(self):
        for data in (b"\xff",bytes(262145),b"",b" \r\n",b"\xef\xbb\xbf "):
            (self.root/"note.md").write_bytes(data)
            self.cli("snapshot","scope.json",code=1)


    def test_conflicting_scope(self):
        data = self.capture()
        for delta in [dict(task="AL/task/wrong"), dict(iteration="IT-0008B"), dict(spec=None),
                      dict(watch=[dict(folder="app", extensions=[".cs"]),self.spec["watch"][1]]),
                      dict(inputs=[r for r in data["inputs"] if r["path"]!="notes/log.txt"]),
                      dict(inputs=[r for r in data["inputs"] if r["path"]!="scope.json"])]:
            with self.subTest(delta=delta):
                self.put("manifest.json",json.dumps(data|delta))
                self.cli("resume","manifest.json",code=1)
                self.cli("publish","store","manifest.json","none",code=1)
        self.assertEqual(self.cli("handoff","store",code=3)["status"],"NO_POINTER")

    def test_blank_note_with_matching_hash(self):
        data=self.capture()
        self.put("note.md"," ")
        for row in data["inputs"]:
            if row["path"]=="note.md":
                row["sha256"]=hashlib.sha256(b" ").hexdigest()
        self.put("manifest.json",json.dumps(data))
        self.cli("resume","manifest.json",code=1)
        self.cli("publish","store","manifest.json","none",code=1)


if __name__=="__main__":
    unittest.main()
