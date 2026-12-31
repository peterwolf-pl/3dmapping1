import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
from unittest.mock import patch,Mock
from tempfile import TemporaryDirectory
import cv2 as cv
import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt,QPoint,QTimer
from PySide6.QtTest import QTest
from app import Studio
from framing import CropDialog,cropped,crop_box,normalize_crop

class CropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_aspect_and_limits(self):
        for size in [(1920,1080),(1080,1920),(1000,1000)]:
            for ratio in (.6,1,1.8):
                for anchor in (0,.5,1):
                    crop=normalize_crop(dict(x=anchor,y=anchor,zoom=2))
                    x,y,w,h=crop_box(size,crop,ratio)
                    self.assertLessEqual(x+w,size[0])
                    self.assertLessEqual(y+h,size[1])
                    self.assertAlmostEqual(w/h,ratio,delta=.01)

    def test_import_pan_batch_and_save(self):
        o=Studio(self.app.primaryScreen())
        self.addCleanup(o.close)
        o.rectified=np.zeros((200,100,3),np.uint8)
        frame=np.zeros((200,400,3),np.uint8)
        frame[:,300:]=255
        with TemporaryDirectory() as tmp:
            path=tmp+"/a.png"
            cv.imwrite(path,frame)
            def accept():
                d=self.app.activeModalWidget()
                d.batch.setChecked(True)
                v=d.canvas
                pos=v.rect().center()
                QTest.mousePress(v,Qt.LeftButton,pos=pos)
                QTest.mouseMove(v,QPoint(v.width()-1,pos.y()))
                QTest.mouseRelease(v,Qt.LeftButton,pos=pos)
                d.accept()
            with patch("app.QFileDialog.getOpenFileNames",return_value=([path,path],"")):
                QTimer.singleShot(40,accept)
                o.load_media()
            self.assertEqual(o.framed(o.frame,0).mean(),255)
            self.assertEqual(o.framed(o.frame,1).mean(),0)
            self.assertEqual(o.frame.shape,frame.shape)
            state=o.snapshot()
            o.restore_snapshot(state)
            self.assertEqual(o.framed(o.frame,0).shape,(200,100,3))
            self.assertEqual(o.framed(o.frame,0).mean(),255)
            with patch.object(CropDialog,"exec",return_value=0):
                o.edit_crop()
            self.assertEqual(o.framed(o.frame,0).mean(),255)

    def test_video_render_and_transition(self):
        o=Studio(self.app.primaryScreen())
        self.addCleanup(o.close)
        with TemporaryDirectory() as tmp:
            path=tmp+"/test.avi"
            frame=np.zeros((128,256,3),np.uint8)
            frame[:,:64]=255
            writer=cv.VideoWriter(path,cv.VideoWriter_fourcc(*"MJPG"),10,(256,128))
            for _ in range(10): writer.write(frame)
            writer.release()
            o.rectified=np.zeros((128,64,3),np.uint8)
            def select_left():
                d=self.app.activeModalWidget()
                d.x.setValue(0)
                d.accept()
            with patch("app.QFileDialog.getOpenFileNames",return_value=([path],"")):
                QTimer.singleShot(40,select_left)
                o.load_media()
            o.size=(64,128)
            o.H=np.eye(3)
            o.cal_quad=np.float32([[0,0],[63,0],[63,127],[0,127]])
            o.mode="media"
            o.preview.set_frame=Mock()
            o.read_at(6)
            o.render(o.frame,preview_only=True)
            self.assertGreater(o.preview.set_frame.call_args.args[0].mean(),250)
            self.assertGreater(o.show_fx.next_image().mean(),250)
            o.release()
