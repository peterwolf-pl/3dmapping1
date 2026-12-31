import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
from unittest.mock import patch,Mock
from tempfile import TemporaryDirectory
import cv2 as cv
import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from app import Studio
from clip_effects import normalize_styles
from effects_ui import motion

class SequenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        photo=tmp.name+"/photo.png"
        movie=tmp.name+"/test.avi"
        cv.imwrite(photo,np.zeros((64,64,3),np.uint8))
        writer=cv.VideoWriter(movie,cv.VideoWriter_fourcc(*"MJPG"),10,(64,64))
        self.assertTrue(writer.isOpened())
        for i in range(40):
            writer.write(np.full((64,64,3),i*5,np.uint8))
        writer.release()
        self.o=o=Studio(self.app.primaryScreen())
        self.addCleanup(o.close)
        o.playlist=[movie,photo]
        o.clip_styles=normalize_styles([{"texts":[{"text":"Łódź"}]}],2)
        o.refresh_queue(0)
        o.show()
        o.view_mode.setCurrentIndex(1)
        self.app.processEvents()
        self.e=o.timeline

    def test_drag_text_and_reorder(self):
        e,o=self.e,self.o
        self.assertEqual(e.clips,[(0.,4.),(4.,5.)])
        def drag(a,b):
            QTest.mousePress(e.track,Qt.LeftButton,pos=a)
            QTest.mouseMove(e.track,b)
            QTest.mouseRelease(e.track,Qt.LeftButton,pos=b)
        drag(QPoint(2,90),QPoint(44,90))
        t=o.clip_styles[0]["texts"][0]
        self.assertEqual(t["span"],[.25,1])
        self.assertEqual(motion(t,.5,4)[0],0)
        drag(QPoint(90,90),QPoint(48,90))
        self.assertEqual(t["span"],[0,.75])
        drag(QPoint(90,55),QPoint(260,55))
        self.assertTrue(o.playlist[1].endswith(".avi"))
        self.assertEqual(o.snapshot()["clip_styles"][1]["texts"][0]["span"],[0,.75])
        e.edit(0,-1,1,3,0)
        self.assertEqual(o.photo_duration(0),8)
        e.seek(0,3)
        e.split()
        self.assertEqual([o.photo_duration(i) for i in (0,1)],[3,5])

    def test_trim_speed_split(self):
        e,o=self.e,self.o
        e.edit(0,-1,-1,1,0)
        e.edit(0,-1,1,-1,0)
        e.speed.setValue(2)
        self.assertEqual(e.clips[0],(0.,1.))
        o.H=np.eye(3)
        o.cal_quad=np.float32([[0,0],[64,0],[64,64],[0,64]])
        o.size=(640,480)
        o.open_output=Mock()
        e.seek(0,.5)
        o.open_output.assert_not_called()
        self.assertEqual(o.frame_index,20)
        e.split()
        self.assertEqual(o.clip_styles[0]["end"],20)
        self.assertEqual(o.clip_styles[1]["first"],20)
        with patch("app.time.monotonic") as clock:
            clock.return_value=0.
            o.restart()
            self.assertEqual(o.frame_index,10)
            clock.return_value=.25
            o.tick()
            self.assertEqual(o.frame_index,15)
            clock.return_value=.5
            o.tick()
            self.assertEqual((o.clip_index,o.frame_index),(1,20))
            self.assertLess(abs(float(o.frame.mean())-100),3)

    def test_scrub_and_restore(self):
        e,o=self.e,self.o
        e.edit(0,-1,-1,.5,0)
        e.speed.setValue(.5)
        e.edit(0,0,-1,1,0)
        QTest.mousePress(e.track,Qt.LeftButton,pos=QPoint(10,12))
        QTest.mouseMove(e.track,QPoint(84,12))
        QTest.mouseRelease(e.track,Qt.LeftButton,pos=QPoint(84,12))
        self.assertEqual(o.frame_index,15)
        state=o.snapshot()
        o.view_mode.setCurrentIndex(0)
        o.restore_snapshot(state)
        self.assertEqual(o.view_mode.currentIndex(),1)
        self.assertEqual(o.frame_index,5)
        self.assertEqual(o.clip_styles[0]["speed"],.5)
        self.assertAlmostEqual(o.clip_styles[0]["texts"][0]["span"][0],1/7)

    def test_freeze_and_restore(self):
        e,o=self.e,self.o
        e.seek(0,1.5)
        e.freeze()
        self.assertEqual(len(o.playlist),4)
        self.assertEqual(o.clip_styles[0]["end"],15)
        self.assertEqual(o.clip_styles[2]["first"],15)
        self.assertTrue(o.is_still(1))
        self.assertIsNone(o.cap)
        o.photo_time.setValue(7)
        o.restore_snapshot(o.snapshot())
        self.assertEqual(o.clip_index,1)
        self.assertEqual(o.photo_duration(1),7)
        self.assertAlmostEqual(o.frame.mean(),75,delta=2)
        e.seek(2,0)
        self.assertEqual(o.frame_index,15)

    def test_reverse_trim_duplicate_and_pause(self):
        e,o=self.e,self.o
        e.edit(0,-1,-1,1,0)
        e.edit(0,-1,1,-1,0)
        e.speed.setValue(2)
        e.duplicate()
        e.reverse()
        self.assertEqual(o.frame_index,29)
        self.assertFalse(o.clip_styles[0]["reverse"])
        self.assertNotEqual(o.clip_styles[1]["texts"][0]["link"],o.clip_styles[0]["texts"][0].get("link"))
        o.H=np.eye(3)
        o.render=Mock()
        with patch("app.time.monotonic") as clock:
            clock.return_value=0.
            o.play()
            clock.return_value=.25
            o.tick()
            self.assertEqual(o.frame_index,24)
            self.assertAlmostEqual(o.frame.mean(),120,delta=2)
            o.pause()
            clock.return_value=2.
            o.play()
            clock.return_value=2.25
            o.tick()
            self.assertEqual(o.frame_index,19)
            clock.return_value=2.75
            o.tick()
            self.assertEqual(o.clip_index,2)

    def test_reverse_freeze_cut(self):
        e,o=self.e,self.o
        e.reverse()
        e.seek(0,1)
        self.assertEqual(o.frame_index,29)
        e.freeze()
        self.assertEqual(o.clip_styles[0]["first"],30)
        self.assertEqual(o.clip_styles[1]["freeze"],29)
        self.assertEqual(o.clip_styles[2]["end"],30)
        e.seek(2,0)
        self.assertEqual(o.frame_index,29)
        e.split()
        self.assertEqual(len(o.playlist),4)

    def test_freeze_first_frame(self):
        e,o=self.e,self.o
        e.seek(0,0)
        e.freeze()
        self.assertEqual(o.clip_styles[0]["freeze"],0)
        self.assertTrue(o.is_still(0))
        self.assertEqual(o.clip_styles[1]["first"],0)
