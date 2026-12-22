import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import music_player as m
from _test_fixtures import TestAudio


class WorseUiTests(TestAudio, unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = m.WorseApp(Path(temp.name))
        self.addCleanup(self.app.quit_app)
        self.app.geometry("1270x832")
        self.app.update()
        self.app.volume(0)
        self.app.add([self.media])
        end = time.time() + 5
        while self.app.scanning and time.time() < end:
            self.app.update()
            time.sleep(0.02)
        self.assertEqual(len(self.app.visible), 5)

    def test_roman_clock(self):
        self.assertEqual(m.roman(1994), "MCMXCIV")
        self.assertEqual(self.app.clock(244), "IV:IV")
        self.assertEqual(self.app.clock(0), "N:N")

    def test_track_needs_second_click(self):
        k = self.app.visible[1]
        self.app.row_click(k)
        self.assertIsNone(self.app.current)
        self.app.row_click(k)
        self.assertEqual(self.app.current, k)

    def test_play_button_moves(self):
        before = self.app.order.index("play")
        self.app.play_and_hide()
        self.app.update()
        self.assertNotEqual(self.app.order.index("play"), before)
        self.assertIsNotNone(self.app.current)

    def test_volume_needs_approval(self):
        a = self.app
        x, y = a.W - 108, a.H - 127
        for answer, expected in ((False, 0), (True, 0.5)):
            with patch.object(m.messagebox, "askyesno", return_value=answer):
                a.cv.event_generate("<ButtonPress-1>", x=x, y=y)
                self.assertEqual(a.engine.volume, 0)
                a.cv.event_generate("<ButtonRelease-1>", x=x, y=y)
                a.update()
            self.assertAlmostEqual(a.engine.volume, expected, places=2)

    def test_settings_need_arithmetic(self):
        with patch.object(m.random, "randint", return_value=3):
            with patch.object(m.simpledialog, "askinteger", return_value=8):
                self.app.settings()
            self.assertFalse(self.app.panel)
            with patch.object(m.simpledialog, "askinteger", return_value=9):
                self.app.settings()
            self.assertTrue(self.app.panel)

    def test_arrows_are_reversed(self):
        self.app.volume(0.5)
        self.app.keys(SimpleNamespace(widget=self.app.cv, keysym="Up", state=0))
        self.assertAlmostEqual(self.app.engine.volume, 0.45)

    def test_sync_finishes(self):
        self.app.start_sync()
        self.app.sync = 99
        self.app.tick()
        self.assertIsNone(self.app.sync)

    def tap(self, x, y):
        for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            self.app.cv.event_generate(event, x=x, y=y)
            self.app.update()

    def test_every_corner_works(self):
        a = self.app
        a.play(a.visible[0])
        a.update()
        top_left, bottom_left = (30, 30), (30, a.H - 67)
        top_right = (a.W - 30, 30)
        self.tap(*top_left)  # next
        self.assertEqual(a.current, a.visible[1])
        self.tap(*bottom_left)  # previous
        self.assertEqual(a.current, a.visible[0])
        self.tap(*top_right)  # pause, then it moves to bottom left
        self.assertTrue(a.engine.paused)
        self.tap(*bottom_left)
        self.assertFalse(a.engine.paused)
        self.tap(*top_left)
        self.assertTrue(a.engine.paused)

    def test_seek_ring(self):
        a = self.app
        a.play(a.visible[0])
        a.engine.pause()
        a.update()
        # Starts at the bottom, runs counter-clockwise: the top is halfway.
        for x, y, part in (
            (a.cx + a.seek_radius, a.cy, 0.25),
            (a.cx, a.cy - a.seek_radius, 0.5),
        ):
            self.tap(x, y)
            self.assertAlmostEqual(
                a.engine.position, a.engine.duration * part, places=1
            )

    def test_ring_tiles_play_and_turn(self):
        a = self.app
        x, y = a.spot(2, 5)
        self.tap(x, y)
        self.assertIsNone(a.current)
        self.tap(x, y)
        self.assertEqual(a.current, a.visible[2])
        a.ticks = a.GAUGE_TICKS - 1
        a.tick()
        self.assertEqual(a.spin, 10)

    def test_every_view_draws_at_minimum_size(self):
        a = self.app
        a.geometry("890x590")
        a.create_list("Мой")
        with patch.object(m.WorseApp, "report_callback_exception") as failed:
            for change in (a.open_picker, a.close_view, a.details, a.details, a.find):
                change()
                a.update()
                a.timeline()
            a.tab = "Основные"
            a.panel = True
            a.redraw()
            a.update()
        failed.assert_not_called()

    def test_mute_corner(self):
        a = self.app
        a.volume(0.5)
        self.tap(a.W - 30, a.H - 67)
        self.assertEqual(a.engine.volume, 0)
