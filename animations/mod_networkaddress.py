"""Scroll the local panel URL, refreshing after Wi-Fi/IP changes."""
import sys
from core import helpers, timing

# MicroPython bytearray.extend requires a buffer, including for single columns.
PUNCTUATION = {'.': b'\x10', ':': b'\x0a', '/': b'\x18\x04\x03',
               '-': b'\x04\x04\x04', ' ': b'\x00\x00'}


def panel_address():
    if sys.implementation.name != 'micropython':
        return 'http://192.0.2.123'  # Clearly documented simulator example.
    import secrets
    if not getattr(secrets, 'web_enabled', True) or not getattr(secrets, 'web_password', ''):
        return 'PANEL OFF'
    import network
    wlan = network.WLAN(network.STA_IF)
    if not wlan.isconnected():
        return 'NO WI-FI'
    ip = wlan.ifconfig()[0]
    if ip == '0.0.0.0':
        return 'NO WI-FI'
    port = getattr(secrets, 'web_port', 80)
    return 'http://' + ip + (':%d' % port if port != 80 else '')


class NetworkAddress:
    def __init__(self, xres, yres, address_provider=None):
        self.xres, self.yres = xres, yres
        self.frame = bytearray(xres * yres * 3)
        self.address_provider = address_provider or panel_address
        self.text = ''
        self.columns = bytearray()
        self.position = -xres
        self.next_check = timing.ticks_ms()

    def _message(self, text):
        self.text = text[:64]
        columns = bytearray()
        for char in self.text.upper():
            if char in PUNCTUATION:
                columns.extend(PUNCTUATION[char])
            else:
                glyph = (helpers.digits_5x3[int(char)] if '0' <= char <= '9'
                         else helpers.letters_5x3.get(char))
                if glyph is None:
                    columns.extend(b'\x00\x00\x00')
                else:
                    for x in range(3):
                        bits = 0
                        for y in range(5):
                            bits |= glyph[y][x] << y
                        columns.append(bits)
            columns.append(0)
        self.columns = columns
        self.position = -self.xres

    def get(self):
        now = timing.ticks_ms()
        if timing.ticks_diff(now, self.next_check) >= 0:
            try:
                text = self.address_provider()
            except OSError:
                text = 'NO WI-FI'
            if text != self.text:
                self._message(text)
            self.next_check = timing.ticks_add(now, 1000)
        for i in range(len(self.frame)):
            self.frame[i] = 0
        scale_y = 2 if self.yres >= 10 else 1
        top = max(0, (self.yres - 5 * scale_y) // 2)
        for x in range(self.xres):
            column = x + self.position
            if not 0 <= column < len(self.columns):
                continue
            bits = self.columns[column]
            for y in range(min(5 * scale_y, self.yres)):
                if bits & (1 << (y // scale_y)):
                    offset = (x * self.yres + top + y) * 3
                    self.frame[offset] = 90
                    self.frame[offset + 1] = 205
                    self.frame[offset + 2] = 255
        self.position += 1
        if self.position >= len(self.columns) + 4:
            self.position = -self.xres
        return True, .08, self.frame
