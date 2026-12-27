"""Reproduce the wire format, timing, cancellation and memory bounds of Studio."""
from base64 import b64encode
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.display import MatrixDisplay
from core.live import LiveController
from tools.panel_preview import preview_controller


def packet(kind='pixels', raw=None, step=250, seconds=5):
    if raw is None:
        raw = bytes([0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255] + [0] * 36 + [0x12] * 128)
    return {'kind': kind, 'step': step, 'seconds': seconds, 'data': b64encode(raw).decode()}


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        clock = patch('core.studio.ticks_ms', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.manager = SimpleNamespace(controller=preview_controller(), paused=False,
                                       preview=True, server=SimpleNamespace(client=None))
        pixels = SimpleNamespace(buf=bytearray(768), ORDER=(1, 0, 2), bpp=3, write=lambda: None)
        self.live = LiveController(self.manager, pixels)
        self.feed = self.live.feed
        self.display = self.live.app.display = MatrixDisplay(self.feed, 16, 16)
        self.display.light(0, 0, 0, 0, 255, 96)
        self.feed.write()

    def test_sprite_channels_and_serpentine_rows_honor_device_brightness(self):
        self.live.control({'studio': packet()})
        self.assertEqual(self.feed.buf[0:6], bytes([96, 0, 0, 0, 96, 0]))
        self.assertEqual(self.feed.buf[48:54], bytes([0, 96, 0, 96, 0, 0]))
        self.assertEqual(len(self.live.clip.data), 176)
        seq = self.feed.sequence
        for self.now in range(0, 5000, 75):
            self.assertTrue(self.live.play_clip())
        self.assertEqual(self.feed.sequence, seq, 'Static clips should not rewrite unchanged LEDs')
        self.now = 5000
        self.assertFalse(self.live.play_clip())
        self.assertIsNone(self.live.clip)
        self.assertIsNone(self.live.previous)
        self.assertEqual(self.feed.buf[45:48], bytes([0, 0, 96]))

    def test_four_frames_advance_from_monotonic_time_and_skip_missed_steps(self):
        palette = bytes(c for i in range(16) for c in (0, 0, 64 * min(3, i)))
        data = palette + b''.join(bytes([17 * i] * 128) for i in range(4))
        self.live.control({'studio': packet(raw=data)})
        for self.now, expected in ((0, 0), (249, 0), (250, 24), (950, 72), (1000, 0), (1600, 48)):
            self.live.play_clip()
            self.assertEqual(self.feed.buf[2], expected)
        self.assertEqual(len(self.live.clip.data), 560)

    def test_centered_static_text_and_scrolling_columns(self):
        color = bytes([255, 127, 0])
        self.live.control({'studio': packet('text', color + b'\x01\x80', 80)})
        for y in range(16):
            index = self.display.map_pixel(7, y) * 3
            expected = bytes([47, 96, 0]) if y in (0, 15) else bytes(3)
            self.assertEqual(self.feed.buf[index:index + 3], expected)
        self.live.control({'studio': packet('text', color + b'\xff\xff' + bytes(32), 80)})
        self.assertEqual(self.feed.buf[3:6], bytes([47, 96, 0]))
        self.now = 80
        self.live.play_clip()
        self.assertEqual(self.feed.buf[6:9], bytes([47, 96, 0]))
        self.assertEqual(self.feed.buf[3:6], bytes(3))

    def test_replacing_and_cancelling_restore_the_original_overlay_and_sparse_base(self):
        base = bytes(self.feed.buf)
        self.display.show_overlay(bytes([255, 255, 255]) + bytes(765), 96)
        overlay = bytes(self.feed.frames[self.feed.head])
        self.assertNotEqual(base, overlay)
        self.live.control({'studio': packet()})
        self.live.control({'studio': packet('text', b'\x10\x20\x30\xff\xff')})
        self.live.control({'studio': None})
        self.assertEqual(self.feed.frames[self.feed.head], overlay)
        self.assertEqual(self.feed.buf, base)
        self.display.apply(False, [(1, 1, (255, 255, 255))], 96)
        self.assertEqual(self.feed.buf[45:48], bytes([0, 0, 96]))
        self.assertEqual(self.feed.buf[51:54], bytes([96, 96, 96]))

    def test_normal_controls_pause_and_invalid_commands(self):
        self.live.control({'studio': packet()})
        original = self.live.clip
        for bad in ({'studio': None, 'module': 0}, {'brightness': 999}, {'studio': False},
                    {'studio': {}}, {'studio': dict(packet(), data='!!!!')}):
            with self.assertRaises(ValueError):
                self.live.control(bad)
            self.assertIs(self.live.clip, original)
        self.live.control({'mode': 2})
        self.assertIsNone(self.live.clip)
        self.live.control({'studio': packet()})
        self.manager.paused = True
        self.assertFalse(self.live.play_clip())
        self.assertIsNone(self.live.clip)
        self.manager.paused = False
        self.live.control({'brightness': 0})
        with self.assertRaises(ValueError):
            self.live.control({'studio': packet()})

    def test_malformed_and_oversize_packets_never_change_output(self):
        seq = self.feed.sequence
        bad = [packet('text', bytes(5), 49), packet('text', bytes(6), 100),
               packet('text', bytes(645), 80, 60), packet('text', bytes(643), 80, 5),
               packet(step=True), packet(step=179), packet(seconds=5.0), packet(seconds=-1),
               packet(seconds=301), packet('unknown'), packet(raw=bytes(561)),
               packet(raw=bytes(48)), dict(packet(), data='a' * 868), dict(packet(), extra=0)]
        for value in bad:
            with self.assertRaises(ValueError):
                self.live.control({'studio': value})
        self.assertIsNone(self.live.clip)
        self.assertEqual(self.feed.sequence, seq)

    def test_deadline_survives_ticks_wrap(self):
        period = 1 << 30
        with patch('core.studio.ticks_diff', lambda a, b: (a - b + period // 2) % period - period // 2):
            self.now = period - 1250
            self.live.control({'studio': packet()})
            self.now = 3749
            self.assertTrue(self.live.play_clip())
            self.now += 1
            self.assertFalse(self.live.play_clip())

    def test_slow_animation_delay_yields_to_a_control_change(self):
        calls = []

        def sleep(seconds, watchdog):
            calls.append(seconds)
            self.live.control({'module': 16})

        self.manager.sleep = sleep
        self.live.animation_delay(.5, None)
        self.assertEqual(calls, [.02])
        self.assertEqual(self.live.app.selected_module, 16)

    def test_slow_animation_delay_yields_to_new_clip(self):
        calls = []

        def sleep(seconds, watchdog):
            calls.append(seconds)
            self.live.control({'studio': packet()})

        self.manager.sleep = sleep
        self.live.animation_delay(.5, None)
        self.assertEqual(calls, [.02])
        self.assertIsNotNone(self.live.clip)
