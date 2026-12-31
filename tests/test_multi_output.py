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
        self.power.start()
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
            with patch("app.QFileDialog.getOpenFileNames",return_value=([path],"")):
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
