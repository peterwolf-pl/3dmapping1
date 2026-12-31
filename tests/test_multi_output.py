"""Run with QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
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
        self.win=MultiStudio()
    def tearDown(self):
        self.win.close()
        self.win.deleteLater()
        self.app.processEvents()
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
