import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from publish_world import publish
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
