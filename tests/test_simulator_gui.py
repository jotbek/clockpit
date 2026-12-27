"""Exercise actual Tk widgets and the background worker without a visible window."""
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from simulator.runtime import SimulatorRuntime


class SimulatorGuiTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from simulator.gui import SimulatorWindow
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest('Tk display is unavailable: {}'.format(error))
        self.root.withdraw()
        self.errors = []
        self.root.report_callback_exception = lambda _type, error, _tb: self.errors.append(error)
        self.runtime = SimulatorRuntime(quiet=True).start()
        self.window = SimulatorWindow(self.root, self.runtime)

    def tearDown(self):
        if hasattr(self, 'window'):
            self.window.close()
            self.assertFalse(self.runtime.worker.is_alive())
            self.assertEqual(self.errors, [])

    def pump_until(self, predicate, timeout=2):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.root.update()
            if predicate():
                return
            time.sleep(0.002)
        self.fail('GUI condition timed out: {}'.format(self.runtime.snapshot()))

    def drain_controls(self):
        serial = self.runtime.post('module', self.runtime.snapshot()['module'])
        self.pump_until(lambda: self.runtime.snapshot()['acknowledged'] >= serial
                        and self.window.pending_selection is None)

    def map_window(self):
        # A withdrawn Tk root alone won't catch a collapsed grid or a canvas
        # that never receives Configure. Exercise the real layout offscreen.
        self.root.overrideredirect(True)
        self.root.attributes('-alpha', 0)
        self.root.geometry('800x540+10000+0')
        self.root.deiconify()
        canvas = self.window.canvas
        self.pump_until(lambda: len(canvas.cells) == 256 and canvas.resize_job is None)

    def key(self, symbol, widget=None, control=False):
        return self.window.key(SimpleNamespace(keysym=symbol, widget=widget or self.root,
                                                state=4 if control else 0))

    def test_gallery_remains_visible_after_resize_language_and_focus_changes(self):
        ui = self.window
        self.map_window()
        self.assertTrue(ui.settings.winfo_ismapped())
        self.assertTrue(ui.brightness.winfo_ismapped())
        self.assertTrue(all(b.winfo_ismapped() and b.winfo_height() > 20 for b in ui.tiles))
        small = ui.canvas.pitch
        ui.language.invoke()
        self.assertEqual(ui.tiles[4].text, 'Spirala')
        self.key('f')
        self.pump_until(lambda: not ui.controls.winfo_ismapped() and ui.canvas.pitch > small)
        self.assertTrue(ui.play.winfo_ismapped())
        self.assertTrue(ui.expand.winfo_ismapped())
        self.key('Escape')
        self.pump_until(lambda: ui.tiles[-1].winfo_ismapped() and ui.canvas.pitch == small)
        self.root.geometry('1160x760+10000+0')
        self.pump_until(lambda: ui.canvas.pitch > small and ui.tiles[-1].winfo_height() > 40)
        self.assertTrue(ui.header.winfo_ismapped())
        self.assertEqual(len(ui.canvas.cells), 256)

    def test_search_in_both_languages_and_keyboard_navigation(self):
        ui = self.window
        ui.search.set('no results here')
        self.assertFalse(ui.matches)
        self.assertEqual(ui.no_match.winfo_manager(), 'place')
        ui.search.set('sPiRaLa')
        self.assertEqual(ui.matches, [4])
        ui.search_enter()
        self.pump_until(lambda: ui.tiles[4].active)
        self.assertEqual(len(ui.matches), len(ui.tiles))
        ui.toggle_language()
        ui.search.set('Tunnel')
        self.assertEqual(ui.matches, [16])
        ui.search_enter()
        self.pump_until(lambda: ui.tiles[16].active and ui.effect.text == 'Dopalacz')
        self.assertIsNone(self.key('m', ui.search_box))
        self.assertEqual(self.key('b'), 'break')
        self.pump_until(lambda: self.runtime.snapshot()['effect'] == 'boosting')
        self.key('Left')
        self.pump_until(lambda: ui.tiles[15].active and ui.effect.text == 'Otwórz portal')
        ui.effect.invoke()
        self.pump_until(lambda: self.runtime.snapshot()['effect'] == 'opening')

    def test_slider_drag_coalesces_input_and_entry_rejects_bad_values(self):
        ui = self.window
        self.runtime.set_paused(True)
        count = self.runtime.snapshot()['requested']
        for value in range(256):
            ui.adjust_level(value)
        self.assertEqual(self.runtime.snapshot()['requested'], count)
        self.pump_until(lambda: self.runtime.snapshot()['brightness'] == 255 and ui.pending_brightness is None)
        self.assertEqual(self.runtime.snapshot()['requested'], count + 1)
        self.assertEqual(ui.percent['text'], '100%')
        for invalid in ('', '256', '-1', '1234', '4.3', '²'):
            ui.level.set(invalid)
            ui.commit_level()
            self.assertEqual(ui.level.get(), '255')
        ui.level.set('0')
        ui.commit_level()
        self.pump_until(lambda: self.runtime.snapshot()['brightness'] == 0)
        self.assertEqual(ui.percent['text'], '0%')
        ui.level.set('32')
        ui.cancel_level()
        self.assertEqual(ui.level.get(), '0')

    def test_paused_playback_speed_mode_and_shortcuts(self):
        ui = self.window
        self.key('space')
        ui.pick(4)
        ui.modes[2].invoke()
        self.pump_until(lambda: ui.step['state'] == 'normal' and ui.tiles[4].active and ui.modes[2].active)
        frozen = self.runtime.simulation_time()
        self.key('bracketright')
        self.assertGreater(self.runtime.snapshot()['speed'], 1)
        self.assertEqual(self.runtime.simulation_time(), frozen)
        ui.speed_reset.invoke()
        self.assertEqual(self.runtime.snapshot()['speed'], 1)
        self.key('period')
        self.pump_until(lambda: self.runtime.simulation_time() > frozen)
        self.assertTrue(self.runtime.snapshot()['paused'])
        ui.play.invoke()
        self.pump_until(lambda: ui.step['state'] == 'disabled')

    def test_raw_inspector_and_png_match_the_displayed_serpentine_frame(self):
        import tkinter as tk
        self.map_window()
        ui = self.window
        self.runtime.set_paused(True)
        matrix = ui.canvas
        data = bytearray(768)
        data[45:48] = bytes((51, 17, 85))  # x=0 on the first row is LED 15, in GRB order.
        data[48:51] = bytes((2, 1, 3))     # x=0 on the second row is LED 16.
        matrix.draw(bytes(data))
        self.key('r')
        x, y = matrix.origin
        self.assertEqual(matrix.at(x+1, y+1), (0, 0, (17, 51, 85)))
        self.assertIsNone(matrix.at(x-1, y))
        self.assertEqual(matrix.image.get(0, 0), (17, 51, 85))
        for col in range(16):
            edge = matrix.x_edges[col]
            self.assertEqual(matrix.at(x+edge, y+1)[0], col)
            self.assertEqual(matrix.at(x+edge, y+1)[2], matrix.image.get(edge, 1))
        self.assertEqual(matrix.pixel(matrix.frame, 16), (1, 2, 3))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'frame.png'

            def choose(**_):
                matrix.draw(bytes(768))  # A newer frame arrives while the dialog is open.
                return str(path)

            with patch('simulator.gui.filedialog.asksaveasfilename', side_effect=choose):
                self.key('s', control=True)
            saved = tk.PhotoImage(master=self.root, file=str(path))
            self.assertEqual((saved.width(), saved.height()), (16, 16))
            self.assertEqual(saved.get(0, 0), (17, 51, 85))
            self.assertEqual(saved.get(0, 1), (1, 2, 3))
            self.assertEqual(saved.get(15, 0), (0, 0, 0))

    def test_preview_keeps_absolute_brightness_and_raw_view_keeps_all_bytes(self):
        self.map_window()
        matrix = self.window.canvas
        x = y = int(matrix.pitch / 2)
        red = []
        for value in (0, 5, 14, 64, 128, 255):
            matrix.draw(bytes((0, value, 0)) * 256)
            red.append(matrix.image.get(x, y)[0])
        self.assertTrue(all(b > a for a, b in zip(red, red[1:])), red)
        self.window.toggle_raw()
        matrix.draw(bytes(channel for i in range(256) for channel in (255-i, i, i//2)))
        for y in range(16):
            for x in range(16):
                i = y * 16 + (x if y % 2 else 15-x)
                self.assertEqual(matrix.image.get(matrix.x_edges[x], matrix.y_edges[y]), (i, 255-i, i//2))

    def test_widgets_at_all_modules_modes_and_extreme_speeds(self):
        cases = 0
        for speed in (0.01, 50):
            self.runtime.set_speed(speed)
            self.window.refresh_speed()
            self.assertEqual(str(self.window.speed_down['state']), 'disabled' if speed == 0.01 else 'normal')
            self.assertEqual(str(self.window.speed_up['state']), 'disabled' if speed == 50 else 'normal')
            for index in range(self.runtime.module_count):
                for mode in range(3):
                    self.window.module_combo.current(index)
                    self.window.module_combo.event_generate('<<ComboboxSelected>>')
                    self.runtime.post('mode', mode)
                    self.runtime.post('brightness', 0 if cases % 2 else 255)
                    self.runtime.post('module', index)
                    self.pump_until(lambda: self.window.pending_selection is None
                                    and self.runtime.snapshot()['acknowledged'] == self.runtime.snapshot()['requested'])
                    self.assertEqual(self.window.module_combo.current(), index)
                    self.assertEqual(self.runtime.snapshot()['mode'], mode)
                    self.assertIsNone(self.runtime.snapshot()['error'])
                    cases += 1
        self.assertEqual(cases, self.runtime.module_count * 6)
        self.assertGreater(self.window.preview_frames, 0)

    def test_short_mouse_click_keyboard_activation_and_hold_release(self):
        self.runtime.set_speed(0.01)
        self.runtime.post('module', 1)
        self.drain_controls()
        button = self.window.buttons['plus']
        button.event_generate('<ButtonPress-1>', x=5, y=5)
        button.event_generate('<ButtonRelease-1>', x=5, y=5)
        serial = self.runtime.post('module', 2)
        self.pump_until(lambda: self.runtime.snapshot()['acknowledged'] >= serial)
        self.assertEqual(self.runtime.snapshot()['module'], 2)
        self.assertFalse(self.window.repeat_jobs)
        self.window.buttons['mode'].invoke()
        self.runtime.post('brightness', 96)
        self.drain_controls()
        self.assertEqual(self.runtime.snapshot()['mode'], 1)
        self.window.press('plus')
        self.pump_until(lambda: self.runtime.snapshot()['brightness'] >= 104, timeout=1)
        self.window.release('plus')
        self.drain_controls()
        brightness = self.runtime.snapshot()['brightness']
        self.assertFalse(self.window.repeat_jobs)
        end = time.monotonic() + 0.2
        while time.monotonic() < end:
            self.root.update()
            time.sleep(0.002)
        self.assertEqual(self.runtime.snapshot()['brightness'], brightness)

    def test_gui_heartbeat_and_clean_exit_at_maximum_speed(self):
        self.runtime.set_speed(50)
        timestamps = []

        def heartbeat():
            timestamps.append(time.monotonic())
            if len(timestamps) < 20:
                self.root.after(10, heartbeat)
        self.root.after(10, heartbeat)
        self.pump_until(lambda: len(timestamps) >= 20)
        self.assertLess(max(b - a for a, b in zip(timestamps, timestamps[1:])), 0.5)
        self.assertGreater(self.window.preview_frames, 1)
        self.window.close()
        self.assertFalse(self.runtime.worker.is_alive())

    def test_worker_failure_is_visible_in_gui(self):
        def fail():
            raise RuntimeError('Injected GUI failure')
        self.runtime.app.control_hook = fail
        self.runtime.post('module', 1)
        self.pump_until(lambda: 'Injected GUI failure' in self.window.status.get())
        self.assertEqual(str(self.window.module_combo['state']), 'disabled')
        self.window.toggle_raw()
        self.assertIn('Injected GUI failure', self.window.status.get())


if __name__ == '__main__':
    unittest.main()
