"""Clock visibility, lifecycle and Viper pointer bounds for the 3D scenes."""
import unittest
from unittest.mock import patch

from animations import mod_pulsar, mod_spiral, mod_tunnel
from animations.mod_pulsar import Pulsar
from animations.mod_spiral import Spiral
from animations.mod_tunnel import Tunnel
from core import flight, helpers, timing
from test_stability import CheckedPointer, PERIOD, tick_diff


class FlightTests(unittest.TestCase):
    def test_motion_uses_wrapping_ticks_and_pauses_without_catching_up(self):
        for cls in (Pulsar, Tunnel):
            with self.subTest(cls=cls), patch.object(timing, 'ticks_diff', tick_diff), \
                    patch.object(timing, 'ticks_ms', side_effect=[PERIOD - 30, 25, 55, 30055, 30105]):
                scene = cls(16, 16)
                full, delay, raw = scene.get()
                self.assertTrue(full)
                self.assertGreaterEqual(delay, 0)
                self.assertIs(raw, scene.frame)
                self.assertEqual(scene.elapsed, 55)
                scene.get()
                self.assertEqual(scene.elapsed, 85)
                prior = bytes(raw)
                scene.get()
                self.assertEqual(raw, prior)
                scene.get()
                self.assertEqual(scene.elapsed, 135)
                self.assertNotEqual(raw, prior)

    def test_buffers_stay_small_whole_cycle_and_overlay_resets(self):
        for cls, total in ((Pulsar, 1162), (Tunnel, 1039)):
            with self.subTest(cls=cls):
                scene = cls(16, 16)
                buffers = [scene.frame, scene.rows]
                buffers.extend([scene.depth, scene.sine] if cls is Pulsar else [scene.centers, scene.angles])
                self.assertEqual(sum(memoryview(b).nbytes for b in buffers), total)
                refs = [id(b) for b in buffers]
                for ms in range(0, scene.PERIOD, 125):
                    scene._scene(ms)
                    self.assertGreaterEqual(max(scene.frame), 130)
                    self.assertLessEqual(max(scene.frame), 255)
                    self.assertGreater(sum(c >= 30 for c in scene.frame), 30)
                    original = bytes(scene.frame)
                    scene.draw_corner_clock((2026, 12, 27, 16, 39, 20))
                    self.assertNotEqual(scene.frame, original)
                    scene._scene(ms)
                    self.assertEqual(scene.frame, original)
                self.assertEqual(refs[:2], [id(scene.frame), id(scene.rows)])
                if cls is Pulsar:
                    self.assertEqual(refs[2:], [id(scene.depth), id(scene.sine)])
                else:
                    self.assertEqual(refs[2:], [id(scene.centers), id(scene.angles)])

    def test_corners_protect_all_digits_from_bright_pixels_and_follow_local_time(self):
        # Both EU changes occur at 01:00 UTC. Also cover midnight rollover.
        examples = (
            ((2026, 3, 29, 0, 59, 59), (1, 59)),
            ((2026, 3, 29, 1, 0, 0), (3, 0)),
            ((2026, 10, 25, 0, 59, 59), (2, 59)),
            ((2026, 10, 25, 1, 0, 0), (2, 0)),
            ((2026, 12, 26, 23, 45, 50), (0, 45)),
        )
        for cls in (Tunnel, Pulsar, Spiral):
            scene = cls(16, 16)
            for utc, hm in examples:
                scene.frame[:] = bytes([255]) * 768
                scene.draw_corner_clock(utc)
                self.assertEqual(scene.minute, hm[0] * 60 + hm[1])
                expected = bytearray([255]) * 768
                for n, value in enumerate(hm):
                    for x in range(n * 8, n * 8 + 8):
                        for y in range(n * 10, n * 10 + 6):
                            start = 3 * (16 * x + y)
                            expected[start:start + 3] = bytes(3)
                    for digit, number in enumerate(divmod(value, 10)):
                        for row, bits in enumerate(helpers.digits_5x3[number]):
                            for col, lit in enumerate(bits):
                                if lit:
                                    x, y = 9 * n + 4 * digit + col, 11 * n + row
                                    start = 3 * (16 * x + y)
                                    expected[start:start + 3] = bytes((255, 191, 56) if n else (172, 225, 255))
                self.assertEqual(scene.frame, expected)

    def test_portal_opens_from_current_pose_and_returns_to_orbit(self):
        p = Pulsar(16, 16)
        p.spin = p.elapsed = 2431
        p._advance(0)
        before = bytes(p.frame)
        self.assertEqual(p.effect_state(), 'portal')
        p.trigger_effect()
        p._advance(0)
        self.assertEqual(p.frame, before)
        for t, name in ((7600, 'opening'), (9600, 'flying'), (13400, 'closing'), (15300, 'portal')):
            p.elapsed = t
            self.assertEqual(p.effect_state(), name)

    def test_four_materials_and_boost_rejoin_same_texture(self):
        t = Tunnel(16, 16)
        for ms, section in ((0, 'neon'), (10000, 'helix'), (16700, 'gates'), (25000, 'stars')):
            t.elapsed = ms
            self.assertEqual(t.section(), section)
            t._scene(ms)
            before = bytes(t.frame)
            t.trigger_effect()
            self.assertEqual(t.effect_state(), 'boosting')
            t._advance(0)
            self.assertEqual(t.frame, before)
            t._advance(2000)
            self.assertNotEqual(t.frame, before)
            t._advance(2000)
            self.assertEqual(t.effect_state(), 'boost')
            self.assertEqual(t.frame, before)

    def test_projection_is_nested_and_all_native_pointer_access_is_bounded(self):
        def p8(buf):
            return CheckedPointer(buf, 8)

        def p16(buf):
            return CheckedPointer(buf, 16)

        with patch.object(flight, 'ptr8', p8):
            for module, cls in ((mod_pulsar, Pulsar), (mod_tunnel, Tunnel)):
                with patch.object(module, 'ptr8', p8), patch.object(module, 'ptr16', p16):
                    for size in ((1, 1), (2, 13), (31, 16), (16, 16), (64, 1), (64, 64)):
                        scene = cls(*size)
                        for ms in range(0, scene.PERIOD, 311 if size == (16, 16) else 2399):
                            if cls is Tunnel:
                                scene.boost_ms = ms % 4000
                            scene._scene(ms)
                            scene.draw_corner_clock((2026, 2, 13, 23, 17, 18))
                            self.assertEqual(len(scene.frame), size[0] * size[1] * 3)
                            if cls is Tunnel:
                                for i in range(0, 64, 2):
                                    dx = scene.centers[i] - scene.centers[i + 2]
                                    dy = scene.centers[i + 1] - scene.centers[i + 3]
                                    self.assertLess(dx * dx + dy * dy, 32 * 32)

    def test_spiral_pointer_bounds_at_multiple_resolutions(self):
        with patch.object(mod_spiral, 'ptr8', lambda buf: CheckedPointer(buf, 8)):
            for size in ((1, 1), (2, 13), (31, 16), (16, 16), (64, 1), (64, 64)):
                scene = Spiral(*size)
                for phase in (0, 7, 113, 114, 255, 256):
                    scene._render(phase)

    def test_invalid_dimensions_are_rejected(self):
        for cls in (Pulsar, Tunnel, Spiral):
            for size in ((0, 1), (1, -1), (65, 16), (16, 65)):
                with self.assertRaises(ValueError):
                    cls(*size)
