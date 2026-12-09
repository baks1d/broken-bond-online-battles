import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from publish_world import publish
from guest_trace import extract, mark
from world_store import Conflict, WorldStore
from world_tool import DEFAULT

class WorldTests(unittest.TestCase):
    def test_persistence_handoff_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp)/"world.sqlite"
            a, b = WorldStore(file), WorldStore(file)
            try:
                a.register("p1","konoha",(0,0,0))
                updated=a.save("p1","konoha",0,(1,2,3))
                with self.assertRaises(Conflict):
                    b.save("p1","konoha",0,(8,8,8))
                moved=b.transfer("t1","p1","konoha","suna",updated.revision,(5,6,7))
                self.assertEqual(a.get("p1"),moved)
                self.assertEqual(a.transfer("t1","p1","konoha","suna",1,(5,6,7)),moved)
                with self.assertRaises(Conflict):
                    a.transfer("t1","p1","konoha","suna",1,(9,9,9))
                with self.assertRaises(Conflict):
                    a.save("p1","konoha",2,(1,2,3))
                b.save("p1","suna",2,(10,10,10))
                self.assertEqual(a.get("p1").revision,3)
            finally:
                a.close(); b.close()
            reopened=WorldStore(file)
            try: self.assertEqual(reopened.get("p1").region,"suna")
            finally: reopened.close()

    def test_guest_trace_does_not_export_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            log=root/"local.log"
            log.write_text("token SECRET-LOCAL\n"
                           "[roam-net-trace] obj=00000001 root=00000002 mat=00000003 pos=1.5,-2,3e0 speed=0.0 PLAYER\n"
                           "[roam-net-trace] obj=00000004 root=00000002 mat=00000003 pos=10,20,30 speed=0.0\n",
                           encoding="utf-8")
            self.assertEqual(extract(log),[{"line":2,"position":[1.5,-2.0,3.0]}])
            output=root/"draft.json"
            mark(DEFAULT,log,"hokage_square",2,output)
            text=output.read_text(encoding="utf-8")
            self.assertNotIn("SECRET-LOCAL",text)
            self.assertNotIn("00000001",text)
            point=next(p for p in json.loads(text)["points"] if p["id"]=="hokage_square")
            self.assertEqual(point["position"],[1.5,-2.0,3.0])
            self.assertTrue(point["evidence"].startswith("operator draft:"))

    def test_publication_requires_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            out=root/"published.json"
            with self.assertRaises(ValueError):
                publish(DEFAULT,root,out)
            p=publish(DEFAULT,root,out,allow_draft=True)
            self.assertTrue(p["draft"])
            self.assertEqual(p["content_sha256"],publish(DEFAULT,root,out,True)["content_sha256"])
            asset=root/"dummy.dds"; asset.write_bytes(b"synthetic fixture")
            w=json.loads(DEFAULT.read_text(encoding="utf-8"))
            w["assets"]=[{"id":"test_asset","path":"dummy.dds","sha256":hashlib.sha256(asset.read_bytes()).hexdigest()}]
            wpath=root/"test.json"; wpath.write_text(json.dumps(w),encoding="utf-8")
            self.assertEqual(len(publish(wpath,root,out,True)["verified_assets"]),1)
            asset.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                publish(wpath,root,out,True)

if __name__=="__main__":
    unittest.main()
