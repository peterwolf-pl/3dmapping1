import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
import json
import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from clip_effects import normalize_styles,normalize_text
from effects_ui import TextDialog,make_text_overlay,apply_text_overlay

class PlacementTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_drag_rotate_resize_save(self):
        old=normalize_text({"text":"Łódź","x":10,"y":10,"width":40,"height":30})
        self.assertEqual((old["space"],old["rotation"]),("mapped",0))
        d=TextDialog([old],np.zeros((360,640,3),np.uint8),None,(640,360),
                     np.float32([[200,0],[400,0],[400,350],[200,350]]))
        d.show()
        self.app.processEvents()
        d.space.setCurrentIndex(1)
        v=d.preview
        def drag(a,b):
            QTest.mousePress(v,Qt.LeftButton,pos=a)
            QTest.mouseMove(v,b)
            QTest.mouseRelease(v,Qt.LeftButton,pos=b)
        drag(QPoint(130,90),QPoint(66,126))
        t=d.result_settings()[0]
        self.assertEqual((t["x"],t["y"]),(0,20))
        drag(QPoint(256,180),QPoint(320,180))
        self.assertEqual(d.layers[0]["width"],50)
        drag(QPoint(160,81),QPoint(205,126))
        saved=json.loads(json.dumps([{"texts":d.result_settings()}]))
        layer=normalize_styles(saved,1)[0]["texts"][0]
        self.assertEqual((layer["rotation"],layer["space"]),(90,"projector"))
        d.close()

    def test_projector_only(self):
        layers=[dict(space="projector",text="A",size=90,x=5,y=5,width=15,height=40,rotation=15)]
        size=(640,360)
        self.assertIsNone(make_text_overlay(size,layers))
        img=np.zeros((360,640,3),np.uint8)
        out=apply_text_overlay(img,make_text_overlay(size,layers,"projector"))
        self.assertTrue(out[:,:180].any())
        self.assertFalse(out[:,200:400].any())

    def test_composite_and_outline(self):
        from app import Studio
        from unittest.mock import Mock
        o=Studio(self.app.primaryScreen())
        o.size=(640,360)
        o.H=np.eye(3)
        o.cal_quad=np.float32([[200,0],[400,0],[400,350],[200,350]])
        o.clip_index=0
        o.clip_styles=normalize_styles([dict(light=dict(enabled=True,mode="solid",color="#ff0000"),
            texts=[dict(space="projector",text="MKA",size=90,x=0,y=20,width=25,height=30)])],1)
        o.mode="media"
        o.display=Mock()
        o.open_output=Mock()
        frame=np.zeros((100,100,3),np.uint8)
        o.render(frame)
        result=o.display.call_args.args[0]
        self.assertTrue(result[:,:170,1].any())
        self.assertTrue(result[0,0,2]>0)
        self.assertFalse(result[:350,250:350].any())
        o.mode="outline"
        o.render(frame)
        self.assertFalse(o.display.call_args.args[0].any())
        o.close()
