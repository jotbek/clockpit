"""Independent references for the native display path, overlaid clock and preview."""
from base64 import b64decode
from itertools import permutations
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from animations import mod_clock
from core import display, live
from test_stability import CheckedPointer


def pixels(count=256, order=(1, 0, 2)):
    return SimpleNamespace(bpp=3, buf=bytearray(count * 3), ORDER=order, write=lambda: None)


class NativeDisplayTests(unittest.TestCase):
    def test_scaling_matches_integer_division_for_every_channel_and_brightness(self):
        matrix = display.MatrixDisplay(pixels(order=(0, 1, 2)), 16, 16)
        data = bytes(v for v in range(256) for _ in range(3))
        matrix.apply(True, data, 255)
        base = bytes(matrix.base)
        self.assertEqual(sorted(base[::3]), list(range(256)))
        for level in range(256):
            expected = bytes(v * level // 255 for v in base)
            matrix.apply(True, data, level)
            self.assertEqual(matrix.buf, expected)
            matrix.set_brightness(255 - level)
            self.assertEqual(matrix.buf, bytes(v * (255 - level) // 255 for v in base))
            self.assertEqual(matrix.base, base)

    def test_native_offsets_and_overlay_for_all_orders_and_rectangular_matrices(self):
        with patch.object(display, 'ptr8', lambda b: CheckedPointer(b, 8)):
            for w, h in ((1, 1), (2, 9), (7, 5), (16, 16), (32, 8)):
                for order in permutations(range(3)):
                    device = pixels(w * h, order)
                    written = []
                    device.write = lambda: written.append(bytes(device.buf))
                    matrix = display.MatrixDisplay(device, w, h)
                    source = bytes((n * 7 + 1) % 256 for n in range(w * h * 3))
                    overlay = bytes(v if n // 3 % 3 == 0 else 0 for n, v in enumerate(source))
                    matrix.apply(True, source, 231)
                    before = bytes(device.buf)
                    matrix.show_overlay(overlay, 101)
                    self.assertEqual(device.buf, before)
                    expected = bytearray(len(source))
                    for x in range(w):
                        for y in range(h):
                            i = (x * h + y) * 3
                            j = ((y + 1) * w - x - 1 if y % 2 == 0 else y * w + x) * 3
                            level = 101 if any(overlay[i:i + 3]) else 231
                            for c in range(3):
                                expected[j + order[c]] = source[i + c] * level // 255
                    self.assertEqual(written, [bytes(expected)])

    def test_failed_or_oversized_overlay_leaves_underlying_pixels_intact(self):
        device = pixels()
        matrix = display.MatrixDisplay(device, 16, 16)
        matrix.apply(True, bytes(range(256)) * 3, 125)
        original = (bytes(matrix.base), bytes(device.buf))

        def fail():
            raise OSError('LED output interrupted')

        device.write = fail
        with patch.object(display, 'ptr8', lambda b: CheckedPointer(b, 8)):
            for lit, error in ((120, OSError), (121, ValueError), (256, ValueError)):
                with self.assertRaises(error):
                    matrix.show_overlay(b'\xff' * (lit * 3) + bytes((256 - lit) * 3), 9)
                self.assertEqual((matrix.base, device.buf), original)

    def test_bad_frame_lengths_and_channel_orders_do_not_reach_native_code(self):
        for args in ((255, (1, 0, 2)), (256, (0, 3, 1)), (256, (1, 0, 0))):
            with self.assertRaises(ValueError):
                display.MatrixDisplay(pixels(*args), 16, 16)
        matrix = display.MatrixDisplay(pixels(), 16, 16)
        with patch.object(display, 'ptr8', side_effect=AssertionError):
            for size, level in ((0, 9), (767, 96), (769, 125), (768, -1), (768, 256)):
                with self.assertRaises(ValueError):
                    matrix.apply(True, bytes(size), level)
                with self.assertRaises(ValueError):
                    matrix.show_overlay(bytes(size), level)
            matrix.buf.pop()
            with self.assertRaises(ValueError):
                matrix.set_brightness(20)

    def test_seconds_trail_matches_previous_fade_and_rolls_over(self):
        with self.assertRaises(ValueError):
            mod_clock.Clock(15, 16)
        clock = mod_clock.Clock(16, 16)
        colors = bytearray(180)
        expected = bytearray(768)
        with patch.object(mod_clock, 'ptr8', lambda b: CheckedPointer(b, 8)), \
                patch.object(mod_clock, 'ptr16', lambda b: CheckedPointer(b, 16)):
            for t in range(250):
                second = t // 2 % 60
                clock.time_s = second
                clock.draw_seconds_pointer()
                for i, v in enumerate(colors):
                    colors[i] = max(v - clock.fading, 0)
                offset = 3 * ((second - 1) % 60)
                colors[offset:offset + 3] = bytes((clock.r_frame, clock.g_frame, clock.b_frame))
                colors[second * 3:second * 3 + 3] = bytes((255, 255, 255))
                for i, p in enumerate(clock.pointer):
                    expected[p * 3:p * 3 + 3] = colors[i * 3:i * 3 + 3]
                self.assertEqual(clock.frame, expected)
                self.assertEqual(clock.pointer_colors, colors)

    def test_mixed_brightness_preview_ring_can_always_be_reconstructed(self):
        feed = live.FrameFeed(pixels())
        dim = bytes(range(16)) * 48
        bright = dim[:-1] + bytes([16])
        originals = [dim, bright, bytes(768), dim[::-1], dim]
        with patch.object(live, 'ticks_ms', side_effect=range(0, 600, 100)):
            feed.write()
            for data in originals:
                feed.buf[:] = data
                feed.write()
        with patch.object(live, 'ptr8', lambda b: CheckedPointer(b, 8)):
            values = feed.snapshot('1', pack=True)['frames']
            self.assertEqual([len(x) for x in values], [3, 2, 3, 3, 3])
            for entry, original in zip(values, originals):
                raw = b64decode(entry[1])
                if len(entry) == 3:
                    self.assertEqual(entry[2], 4)
                    self.assertEqual(len(raw), 384)
                    raw = bytes(c for v in raw for c in (v >> 4, v & 15))
                self.assertEqual(raw, original)
        self.assertEqual([b64decode(b) for dt, b in feed.snapshot('1')['frames']], originals)
        self.assertEqual(feed.snapshot('6', pack=True)['frames'], [])
        self.assertEqual(live._nibbles(bytes(7), bytearray(3)), 0)
