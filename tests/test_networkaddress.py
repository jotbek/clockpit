"""Scrolling URL correctness, network status, timing and bounded frame buffers."""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from animations import mod_networkaddress as module
from animations.mod_networkaddress import NetworkAddress
from core import timing


class NetworkAddressTests(unittest.TestCase):
    def test_punctuation_and_unknown_glyphs_use_micropython_buffers(self):
        class BufferOnly(bytearray):
            def extend(self, data):
                super().extend(memoryview(data))

        with patch.object(module, 'bytearray', BufferOnly, create=True):
            animation = NetworkAddress(16, 16, lambda: '.:/- ?')
            animation.get()
            self.assertEqual(list(animation.columns), [
                16, 0, 10, 0, 24, 4, 3, 0, 4, 4, 4, 0, 0, 0, 0, 0, 0, 0, 0])

    def test_scroll_preserves_frame_buffer_and_covers_all_glyph_columns(self):
        with patch.object(timing, 'ticks_ms', return_value=0):
            animation = NetworkAddress(16, 16, lambda: 'http://192.0.2.123:8080')
            full, delay, frame = animation.get()
            self.assertTrue(full)
            self.assertEqual(delay, .08)
            self.assertEqual(animation.text, 'http://192.0.2.123:8080')
            self.assertFalse(any(frame))  # Enters from the right edge.
            columns = animation.columns
            self.assertLess(len(columns), 256)
            changed = False
            for _ in range(500):
                self.assertIs(animation.get()[2], frame)
                self.assertIs(animation.columns, columns)
                self.assertEqual(len(frame), 768)
                changed |= any(frame)
                self.assertTrue(-16 <= animation.position < len(columns) + 4)
            self.assertTrue(changed)

    def test_ip_change_and_disconnect_reset_scroll_at_next_check_across_wrap(self):
        period = 1 << 30
        now = [period - 500]
        messages = ['http://198.51.100.1', 'http://198.51.100.2', 'NO WI-FI']
        address = Mock(side_effect=messages)
        difference = lambda end, start: (end - start + period // 2) % period - period // 2
        with patch.object(timing, 'ticks_ms', lambda: now[0]), \
             patch.object(timing, 'ticks_diff', difference), \
             patch.object(timing, 'ticks_add', lambda start, delta: (start + delta) % period):
            animation = NetworkAddress(16, 16, address)
            animation.get()
            now[0] = 499
            animation.get()
            self.assertEqual(address.call_count, 1)
            now[0] = 500
            animation.get()
            self.assertEqual(animation.text, messages[1])
            self.assertEqual(animation.position, -15)
            now[0] = 1500
            animation.get()
            self.assertEqual(animation.text, 'NO WI-FI')

    def test_device_url_port_and_disabled_or_disconnected_states(self):
        wlan = Mock()
        wlan.isconnected.return_value = True
        wlan.ifconfig.return_value = ('192.0.2.42', '', '', '')
        secrets = SimpleNamespace(web_password='not-a-real-password')
        network = SimpleNamespace(STA_IF=0, WLAN=Mock(return_value=wlan))
        with patch.object(module, 'sys', SimpleNamespace(implementation=SimpleNamespace(name='micropython'))), \
             patch.dict(sys.modules, {'secrets': secrets, 'network': network}):
            self.assertEqual(module.panel_address(), 'http://192.0.2.42')
            secrets.web_port = 8080
            self.assertEqual(module.panel_address(), 'http://192.0.2.42:8080')
            wlan.isconnected.return_value = False
            self.assertEqual(module.panel_address(), 'NO WI-FI')
            secrets.web_enabled = False
            self.assertEqual(module.panel_address(), 'PANEL OFF')
            secrets.web_enabled = True
            secrets.web_password = ''
            self.assertEqual(module.panel_address(), 'PANEL OFF')

    def test_small_resolution_and_network_read_error_stay_inside_buffer(self):
        for width, height in ((7, 5), (3, 2), (16, 16)):
            with patch.object(timing, 'ticks_ms', return_value=0):
                animation = NetworkAddress(width, height, Mock(side_effect=OSError('offline')))
                for _ in range(100):
                    self.assertEqual(len(animation.get()[2]), width * height * 3)
                self.assertEqual(animation.text, 'NO WI-FI')


if __name__ == '__main__':
    unittest.main()
