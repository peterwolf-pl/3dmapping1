import unittest
from playlist import next_index,project_playlist

class PlaylistTests(unittest.TestCase):
    def test_loop_order(self):
        i=0; observed=[]
        for _ in range(7):
            observed.append(i); i=next_index(i,3,True)
        self.assertEqual(observed,[0,1,2,0,1,2,0])

    def test_no_loop(self):
        self.assertEqual(next_index(0,2,False),1)
        self.assertIsNone(next_index(1,2,False))

    def test_single_and_empty(self):
        self.assertEqual(next_index(0,1,True),0)
        self.assertIsNone(next_index(0,1,False))
        self.assertIsNone(next_index(-1,0,True))

    def test_project_compatibility(self):
        self.assertEqual(project_playlist({"media":"old.mp4"}),["old.mp4"])
        self.assertEqual(project_playlist({"media":"old.mp4","playlist":[]}),[])
        self.assertEqual(project_playlist({"playlist":["a.mp4","b.mov","a.mp4"]}),["a.mp4","b.mov","a.mp4"])
        with self.assertRaises(ValueError): project_playlist({"playlist":"bad"})
