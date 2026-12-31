import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import json
import unittest
import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from clip_effects import normalize_styles,normalize_text,MOTIONS
from effects_ui import TextDialog,cache_layers,draw_layers,motion

class TextMotion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_share_edit_unlink(self):
        paths=["same.mov","same.mov","other.png"]
        styles=normalize_styles([{"texts":[{"text":"A"},{"text":"B"}]},
                                 {"texts":[{"text":"C"}]}],3)
        def editor(i):
            return TextDialog(styles[i]["texts"],None,playlist=paths,styles=styles,row=i)
        d=editor(0)
        d.files.item(1).setCheckState(Qt.Checked)
        d.anim["enter"][0].setCurrentIndex(1)
        d.anim["exit"][0].setCurrentIndex(2)
        d.anim["exit"][1].setValue(800)
        d.start_demo()
        d.demo_tick()
        d.apply_to(styles)
        d.close()
        styles=normalize_styles(json.loads(json.dumps(styles)),3)
        self.assertEqual([len(s["texts"]) for s in styles],[2,2,0])
        d=editor(1)
        d.list.setCurrentRow(1)
        self.assertEqual(d.files.item(0).checkState(),Qt.Checked)
        self.assertEqual(d.anim["exit"][1].value(),800)
        d.text.setPlainText("MKA")
        d.set_targets(True)
        d.apply_to(styles)
        self.assertEqual(styles[0]["texts"][0]["text"],"MKA")
        self.assertEqual(styles[2]["texts"][0]["exit"],"hop")
        d.files.item(0).setCheckState(Qt.Unchecked)
        d.apply_to(styles)
        self.assertEqual([t["text"] for t in styles[0]["texts"]],["B"])
        self.assertEqual(styles[1]["texts"][0]["text"],"C")
        d.close()

    def test_short_clip(self):
        for kind in MOTIONS[1:]:
            t=normalize_text(dict(enter=kind,exit=kind))
            self.assertEqual(motion(t,0,.2)[0],0)
            self.assertAlmostEqual(motion(t,.1,.2)[0],1)
            self.assertEqual(motion(t,.2,.2)[0],0)

    def test_fade_pixels(self):
        for space in ("projector","mapped"):
            layer=dict(text="MKA",space=space,enter="fade",exit="hop",size=120)
            cache=cache_layers((320,180),[layer],space)
            frame=np.zeros((180,320,3),np.uint8)
            values=[int(draw_layers(frame,cache,t,3).max()) for t in [0,.3,1,3]]
            self.assertEqual(values,[0,128,255,0])
            self.assertFalse(frame.any())

    def test_still_pause_and_loop(self):
        from app import Studio
        from unittest.mock import patch,Mock
        from tempfile import TemporaryDirectory
        import cv2
        with TemporaryDirectory() as tmp, patch("app.time.monotonic") as clock:
            o=Studio(self.app.primaryScreen())
            o.size=(320,180)
            o.H=np.eye(3)
            o.cal_quad=np.float32([[0,0],[319,0],[319,179],[0,179]])
            o.display=Mock()
            o.open_output=Mock()
            path=tmp+"/a.png"
            cv2.imwrite(path,np.zeros((180,320,3),np.uint8))
            o.playlist=[path]
            o.clip_styles=normalize_styles([{"texts":[dict(text="A",size=120,enter="fade",exit="hop")]}],1)
            o.still_seconds.setValue(3)
            clock.return_value=0.
            o.restart()
            self.assertFalse(o.display.call_args.args[0].any())
            clock.return_value=1.
            o.tick()
            o.pause()
            clock.return_value=10.
            o.play()
            self.assertTrue(o.display.call_args.args[0].any())
            clock.return_value=12.1
            o.tick()
            self.assertFalse(o.display.call_args.args[0].any())
            self.assertEqual(o.still_elapsed,0)
            o.close()
