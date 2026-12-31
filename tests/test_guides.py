import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
import numpy as np
import cv2 as cv
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from effects_ui import TextDialog
from guides import grid_lines

target=np.float32([[200,60],[420,100],[500,320],[160,290]])

class Guides(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_extensions(self):
        H=cv.getPerspectiveTransform(target,np.float32([[0,0],[1,0],[1,1],[0,1]]))
        lines=grid_lines(640,360,target,8,12)
        self.assertTrue(any(k<0 for _,k,_ in lines))
        self.assertTrue(any(k>(8,12)[axis] for axis,k,_ in lines))
        for axis,k,line in lines:
            for p in (line.p1(),line.p2()):
                v=H@[p.x(),p.y(),1.]
                self.assertAlmostEqual(v[axis]/v[2],k/(8,12)[axis],places=5)

    def test_drag_and_overlay(self):
        d=TextDialog([dict(text="MKA",x=20,y=30,width=50,height=35)],np.zeros((360,640,3),np.uint8),None,(640,360),target)
        self.addCleanup(d.close)
        d.show()
        self.app.processEvents()
        v=d.preview
        original=v.pixmap().cacheKey()
        on=v.grab().toImage()
        d.grid.setChecked(False)
        self.assertNotEqual(on,v.grab().toImage())
        self.assertEqual(original,v.pixmap().cacheKey())
        r,tr,_=v.geometry_for_layer()
        a=tr.map(r.center()).toPoint()
        b=a+QPoint(28,16)
        QTest.mousePress(v,Qt.LeftButton,pos=a)
        QTest.mouseMove(v,b)
        QTest.mouseRelease(v,Qt.LeftButton,pos=b)
        r,tr,_=v.geometry_for_layer()
        self.assertLess((tr.map(r.center()).toPoint()-b).manhattanLength(),3)
        d.restore_guides(dict(cols=16,rows=9,alpha=35,enabled=True))
        self.assertEqual(d.guide_settings(),dict(cols=16,rows=9,alpha=35,enabled=True,full=True))
        d.space.setCurrentIndex(1)
        self.assertTrue(d.view_transform.isIdentity())
        self.assertTrue(d.full_view())
