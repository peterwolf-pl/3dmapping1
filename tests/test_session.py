import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch,MagicMock
from session import SessionStore,profile_key,KeepAwake

class SessionTests(unittest.TestCase):
    def test_roundtrip(self):
        with TemporaryDirectory() as tmp:
            store=SessionStore(Path(tmp)/"settings"/"session.json")
            self.assertEqual(store.load(),{})
            state={"version":1,"keep_awake":True,"outputs":[{"screen_key":["A",1],"homography":[[1,0,0],[0,1,0],[0,0,1]],"playlist":["b.mov","a.mp4"]}]}
            store.save(state)
            self.assertEqual(store.load(),state)
            self.assertEqual(list(store.path.parent.glob("*.tmp")),[])
    def test_bad_session_not_overwritten(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"session.json"; p.write_text("invalid")
            with self.assertRaises(ValueError): SessionStore(p).load()
            self.assertEqual(p.read_text(),"invalid")
    def test_profiles_distinct(self):
        self.assertNotEqual(profile_key(["same",0]),profile_key(["same",1]))
    def test_mac_assertion_lifetime(self):
        proc=MagicMock(); proc.poll.return_value=None
        with patch("session.sys.platform","darwin"),patch("session.subprocess.Popen",return_value=proc) as popen:
            awake=KeepAwake(); awake.ensure(); awake.ensure()
            self.assertEqual(popen.call_count,2)
            self.assertIn("-w",popen.call_args_list[0].args[0])
            self.assertIn("-u",popen.call_args_list[1].args[0])
            awake.stop()
            self.assertTrue(proc.terminate.called)
