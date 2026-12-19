"""SG04. Pre-publication review in an isolated workspace."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import subprocess
import sys

CLI = Path(sys.argv.pop(1)).resolve(strict=True)


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = self.root/"store"
        (self.root/"app").mkdir()
        for name in ("START.MD","a.md","b.md","app/test.py","data.bin"):
            (self.root/name).write_bytes(b"private-"+name.encode())
        self.spec = dict(schema=1, iteration="IT-0008B", task="AL/task/test",note="a.md",
                         include=["data.bin"], watch=[dict(folder="app",extensions=[".py"])])
        self.capture()

    def cli(self, op, *args, code=0):
        p = subprocess.run(["dotnet",CLI,op,".",*args],cwd=self.root,capture_output=True,timeout=10)
        self.assertEqual(p.returncode,code,(p.stdout,p.stderr))
        self.assertNotIn(b"private-",p.stdout)
        if code==1:
            self.assertFalse(p.stdout)
            self.assertTrue(p.stderr)
            return
        return json.loads(p.stdout)

    def capture(self):
        (self.root/"spec.json").write_text(json.dumps(self.spec))
        self.manifest=self.root/"manifest.json"
        value=self.cli("snapshot","spec.json")
        self.manifest.write_bytes(json.dumps(value).encode())

    def preview(self,expected="none",code=0):
        before=self.tree()
        view=self.cli("preview","store",self.manifest,expected,code=code)
        self.assertEqual(before,self.tree())
        return view

    def tree(self):
        return {p.relative_to(self.root):p.read_bytes() if p.is_file() else None
                for p in self.root.rglob("*")}

    def publish(self,previous="none"):
        view=self.preview(previous)
        digest=hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        self.assertEqual(view["manifestSha256"],digest)
        result=self.cli("publish","store",self.manifest,previous,digest)
        self.assertEqual(result["version"],view["version"])
        return result["version"]

    def test_initial_and_unchanged(self):
        d=self.preview()["delta"]
        self.assertEqual(d["added"],["START.MD","a.md","app/test.py","data.bin","spec.json"])
        self.assertIsNone(d["before"])
        self.assertFalse(self.store.exists())
        v=self.publish()
        d=self.preview(v)["delta"]
        self.assertFalse(d["watchChanged"] or d["added"] or d["removedFromScope"] or d["changed"])
        self.assertEqual(d["unchanged"],5)

    def test_scope_and_task(self):
        v=self.publish()
        self.spec.update(iteration="IT-0008C",task="SG/task/new",note="b.md",include=[])
        self.spec["watch"][0]["extensions"].append(".cs")
        (self.root/"app/New.cs").touch()
        self.capture()
        d=self.preview(v)["delta"]
        self.assertTrue(d["watchChanged"])
        self.assertEqual(d["after"]["task"],"SG/task/new")
        self.assertEqual(d["added"],["app/New.cs","b.md"])
        self.assertEqual(d["removedFromScope"],["a.md","data.bin"])
        self.assertEqual(d["changed"],["spec.json"])
        self.assertEqual(d["unchanged"],2)
        self.assertTrue((self.root/"data.bin").exists())

    def test_stale_and_conflict(self):
        v=self.publish()
        (self.root/"data.bin").write_bytes(b"new")
        self.assertEqual(self.preview(v,3)["status"],"STALE")
        self.assertEqual(self.preview("none",4)["actual"],v)
        self.capture()
        self.assertEqual(self.preview(v)["delta"]["changed"],["data.bin"])

    def test_digest_changed(self):
        v=self.publish()
        digest=self.preview(v)["manifestSha256"]
        self.manifest.write_bytes(self.manifest.read_bytes()+b" ")
        before=self.tree()
        result=self.cli("publish","store",self.manifest,v,digest,code=4)
        self.assertEqual(result["status"],"CANDIDATE_CHANGED")
        self.assertEqual(before,self.tree())
        self.cli("publish","store",self.manifest,v,"xxx",code=1)

    def test_lost_head_or_damaged_history(self):
        v=self.publish()
        head=self.store/"current.json"
        head.unlink()
        self.spec.update(note="b.md")
        self.capture()
        self.preview("none",1)
        self.assertFalse(head.exists())
        archive=self.store/(v+".json")
        d=json.loads(archive.read_bytes())
        head.write_bytes(json.dumps(d["head"]).encode())
        archive.write_text("{}")
        self.preview(v,1)

    def test_v1_transition(self):
        old=json.loads(self.manifest.read_bytes())
        old.update(schema=1)
        del old["watch"],old["spec"]
        self.manifest.write_bytes(json.dumps(old).encode())
        v=self.publish()
        self.capture()
        d=self.preview(v)["delta"]
        self.assertEqual((d["before"]["schema"],d["after"]["schema"]),(1,2))
        self.assertTrue(d["watchChanged"])

    def test_one_of_125(self):
        for i in range(120):
            (self.root/f"app/f{i}.py").touch()
        self.capture()
        old=len(self.manifest.read_bytes())
        v=self.publish()
        (self.root/"app/f33.py").write_text("adjusted")
        self.capture()
        p=subprocess.check_output(["dotnet",CLI,"preview",".","store",self.manifest,v],cwd=self.root,timeout=10)
        both=old+len(self.manifest.read_bytes())
        print("single change, preview bytes",len(p),"both manifests bytes",both)
        self.assertLess(len(p),both)
        delta=json.loads(p)["delta"]
        self.assertEqual(delta["unchanged"],124)
        self.assertEqual(delta["changed"],["app/f33.py"])


if __name__=="__main__":
    unittest.main()
