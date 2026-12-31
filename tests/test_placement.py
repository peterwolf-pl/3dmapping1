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
        def at(x,y):
            return QPoint(round(x*v.width()),round(y*v.height()))
        drag(at(.2,.25),at(.1,.35))
        t=d.result_settings()[0]
        self.assertAlmostEqual(t["x"],0,delta=100/v.width())
        self.assertAlmostEqual(t["y"],20,delta=100/v.height())
        drag(at(.4,.5),at(.5,.5))
        self.assertEqual(d.layers[0]["width"],50)
        r,_,handle=v.geometry_for_layer()
        drag(handle.toPoint(),(r.center().toPoint()+QPoint(60,0)))
        saved=json.loads(json.dumps([{"texts":d.result_settings()}]))
        layer=normalize_styles(saved,1)[0]["texts"][0]
        self.assertEqual(layer["space"],"projector")
        self.assertAlmostEqual(layer["rotation"],90,delta=1)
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

    def test_corner_drag_rotated_and_stretched(self):
        from effects_ui import corners, unit_quad
        t=dict(text="MKA",x=25,y=30,width=40,height=35,rotation=12,stretch_x=110)
        d=TextDialog([t],np.zeros((360,640,3),np.uint8))
        d.show()
        self.app.processEvents()
        d.pin_mode.setChecked(True)
        v=d.preview
        for i in range(4):
            r,tr,_=v.geometry_for_layer()
            before=[tr.map(c) for c in corners(r)]
            a=before[i].toPoint()
            b=a+QPoint(9,12)
            QTest.mousePress(v,Qt.LeftButton,pos=a)
            QTest.mouseMove(v,b)
            QTest.mouseRelease(v,Qt.LeftButton,pos=b)
            _,after,_=v.geometry_for_layer()
            for j,c in enumerate(corners(r)):
                desired=before[j]+(b-a) if i==j else before[j]
                self.assertLess((after.map(c)-desired).manhattanLength(),.1)
        pins=d.layers[0]["pins"]
        self.assertNotEqual(pins,unit_quad())
        d.spins["stretch_y"].setValue(140)
        saved=json.loads(json.dumps([{"texts":d.result_settings()}]))
        layer=normalize_styles(saved,1)[0]["texts"][0]
        self.assertEqual(layer["pins"],pins)
        self.assertEqual(layer["stretch_y"],140)
        d.reset_warp()
        self.assertEqual(d.layers[0]["pins"],unit_quad())
        self.assertEqual(d.layers[0]["rotation"],12)
        d.close()

    def test_warp_both_spaces_and_invalid_pins(self):
        from clip_effects import unit_quad
        self.assertEqual(normalize_text(dict(pins=[[0,0],[1,1],[1,0],[0,1]]))["pins"],unit_quad())
        for space in ("projector","mapped"):
            layer=dict(text="MKA",space=space,x=25,y=25,width=50,height=50,
                       background=True,bg_opacity=100,bg_color="#ffffff",
                       pins=[[.4,0],[1,0],[1,1],[0,1]])
            out=apply_text_overlay(np.zeros((200,400,3),np.uint8),
                                   make_text_overlay((400,200),[layer],space))
            self.assertFalse(out[60,115].any())
            self.assertTrue(out[140,115].any())
            self.assertTrue(out[65,220].any())

    def test_sidebar_preserves_preview(self):
        from app import Studio
        from effects_ui import LightDialog
        from clip_effects import default_style
        for d in (Studio(),TextDialog([{}],None),LightDialog(["a"],[default_style()],0,(1920,1080),None)):
            d.resize(1280,600)
            d.show()
            self.app.processEvents()
            panels=d.panels
            preview=d.tabs if hasattr(d,"tabs") else d.preview
            before=preview.geometry()
            self.assertGreater(before.width(),800)
            bar=panels.scroll.verticalScrollBar()
            self.assertGreater(bar.maximum(),0)
            bar.setValue(bar.maximum())
            self.app.processEvents()
            self.assertEqual(before,preview.geometry())
            panels.setSizes([700,550])
            self.app.processEvents()
            self.assertLess(preview.width(),before.width())
            d.close()
