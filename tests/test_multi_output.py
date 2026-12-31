"""Run with QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import cv2 as cv
import numpy as np
try:
    from PySide6.QtWidgets import QApplication
    from app import MultiStudio
except ImportError:
    QApplication=None

@unittest.skipIf(QApplication is None,"PySide6 unavailable")
class MultiOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.env=patch.dict(os.environ,{"MAPPING_SESSION_PATH":str(Path(self.temp.name)/"session.json")})
        self.env.start()
        self.power=patch("app.KeepAwake")
        self.power.start().return_value.ensure.return_value='Test awake'
        self.win=MultiStudio()
    def tearDown(self):
        self.win.close()
        self.win.deleteLater()
        self.app.processEvents()
        self.power.stop(); self.env.stop(); self.temp.cleanup()
    def test_one_output_per_display(self):
        screen=self.app.primaryScreen()
        self.win.add_output(screen)
        n=len(self.win.outputs)
        self.win.add_output(screen)
        self.assertEqual(len(self.win.outputs),n)
        output=next(o for o in self.win.outputs if o.assigned_screen==screen)
        self.assertIs(output.target_screen(),screen)
        self.assertFalse(output.screen.isEnabled())
    def test_blackout_stops_timer(self):
        self.win.add_output(self.app.primaryScreen())
        output=self.win.outputs[-1]
        output.timer.start(100)
        self.win.black_all()
        self.assertFalse(output.timer.isActive())
        self.assertEqual(output.mode,"black")
    def test_no_ready_channels(self):
        self.win.play_all()
        self.assertIn("Brak",self.win.status.text())

    def test_playlist_filename_and_playback(self):
        self.win.add_output(self.app.primaryScreen())
        output=self.win.outputs[-1]
        with TemporaryDirectory() as temp:
            path=str(Path(temp)/"door.png")
            self.assertTrue(cv.imwrite(path,np.zeros((24,32,3),np.uint8)))
            with patch("app.QFileDialog.getOpenFileNames",return_value=([path],"")), patch("app.CropDialog.exec",return_value=1):
                output.load_media()
            self.assertIn("door.png",output.queue.item(0).text())
            self.assertEqual(output.clip_index,0)
            output.H=np.eye(3)
            with patch.object(output,"render"):
                output.play()
                self.assertIn("door.png",output.status.text())
                self.assertTrue(output.timer.isActive())
                output.advance_clip()
                self.assertEqual(output.clip_index,0)
                self.assertTrue(output.timer.isActive())
            output.pause()

    def test_unreadable_media_has_clear_error(self):
        self.win.add_output(self.app.primaryScreen())
        output=self.win.outputs[-1]
        with TemporaryDirectory() as temp:
            path=str(Path(temp)/"missing.mp4")
            with self.assertRaisesRegex(ValueError,"missing.mp4"):
                output.set_media(path)

    def test_text_rendering(self):
        from effects_ui import make_text_overlay,apply_text_overlay
        frame=np.zeros((270,480,3),np.uint8)
        settings=[dict(text="Muzeum",size=120,x=10,y=10,width=80,height=50,color="#ffffff")]
        cache=make_text_overlay((480,270),settings)
        self.assertIsNotNone(cache)
        rendered=apply_text_overlay(frame,cache)
        self.assertTrue(rendered.any())
        self.assertFalse(frame.any())

    def test_styles_follow_playlist_reorder(self):
        from clip_effects import default_style
        self.win.add_output(self.app.primaryScreen())
        output=self.win.outputs[-1]
        output.playlist=["a.mp4","b.mp4"]
        output.clip_styles=[default_style(),default_style()]
        output.clip_styles[0]["light"]["enabled"]=True
        output.clip_styles[0]["texts"]=[{"text":"A"}]
        output.refresh_queue(0)
        output.move_selected(1)
        self.assertEqual(output.playlist,["b.mp4","a.mp4"])
        self.assertTrue(output.clip_styles[1]["light"]["enabled"])
        self.assertEqual(output.clip_styles[1]["texts"][0]["text"],"A")
        snap=output.snapshot()
        self.assertTrue(snap["clip_styles"][1]["light"]["enabled"])
        output.remove_selected()
        self.assertEqual(len(output.clip_styles),1)

    def test_checkboxes_skip_restore_and_reorder(self):
        from PySide6.QtCore import Qt
        from clip_effects import normalize_styles
        self.win.add_output(self.app.primaryScreen())
        o=self.win.outputs[-1]
        path=str(Path(self.temp.name)/"a.png")
        cv.imwrite(path,np.zeros((24,32,3),np.uint8))
        o.playlist=[path]*3
        o.clip_styles=normalize_styles(None,3)
        o.refresh_queue(0)
        o.queue.item(1).setCheckState(Qt.Unchecked)
        o.restore_snapshot(o.snapshot())
        self.assertEqual(o.included_rows(),[0,2])
        o.H=np.eye(3)
        with patch.object(o,"render"),patch.object(o,"open_output"):
            o.restart()
            o.advance_clip()
            self.assertEqual(o.clip_index,2)
            o.step(-1)
            self.assertEqual(o.clip_index,0)
            o.queue.item(0).setCheckState(Qt.Unchecked)
            self.assertEqual(o.clip_index,2)
            o.move_selected(-1)
            self.assertEqual(o.included_rows(),[1])
            o.advance_clip()
            self.assertEqual(o.clip_index,1)
            o.queue.item(1).setCheckState(Qt.Unchecked)
            self.assertEqual(o.mode,"black")
            self.assertFalse(o.timer.isActive())
            self.assertEqual(o.included_rows(),[])
            o.queue.item(2).setCheckState(Qt.Checked)
            o.loop.setChecked(False)
            o.play()
            o.advance_clip()
            self.assertTrue(o.finished)
            self.assertEqual(o.clip_index,2)
    def test_independent_photo_times(self):
        from clip_effects import normalize_styles
        self.win.add_output(self.app.primaryScreen())
        o=self.win.outputs[-1]
        path=str(Path(self.temp.name)/"duplicate.png")
        cv.imwrite(path,np.zeros((24,32,3),np.uint8))
        o.playlist=[path,path,"video.mov"]
        o.clip_styles=normalize_styles(None,3)
        o.refresh_queue(0)
        o.photo_time.setValue(2)
        o.queue.setCurrentRow(1)
        o.photo_time.setValue(8)
        o.still_seconds.setValue(6)
        o.move_selected(-1)
        o.restore_snapshot(o.snapshot())
        self.assertEqual([o.photo_duration(i) for i in range(2)],[8,2])
        self.assertIn("[8 s]",o.queue.item(0).text())
        o.queue.setCurrentRow(2)
        self.assertFalse(o.photo_time.isEnabled())
        o.H=np.eye(3)
        with patch.object(o,"render"),patch.object(o,"open_output"),patch("app.time.monotonic") as clock:
            clock.return_value=0.
            o.restart()
            o.queue.setCurrentRow(1)
            clock.return_value=7.9
            o.tick()
            self.assertEqual(o.clip_index,0)
            clock.return_value=8.
            o.tick()
            self.assertEqual(o.clip_index,1)
            o.pause()
        o.photo_reset.click()
        self.assertEqual(o.photo_duration(1),6)
