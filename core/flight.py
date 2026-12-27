"""Shared animation timing and corner digits for scenes that redraw every LED."""
from core import timing
from core.localtime import local_seconds
from core.native import micropython, ptr8


class Flight:
    def __init__(self, xres, yres, delay):
        if not (1 <= xres <= 64 and 1 <= yres <= 64):
            raise ValueError('Scene dimensions must be between 1 and 64')
        self.xres, self.yres = xres, yres
        self.delay = delay
        self.frame = bytearray(xres * yres * 3)
        self.rows = bytearray(10)
        self.minute = -1
        self.elapsed = 0
        self.last = timing.ticks_ms()

    def get(self):
        now = timing.ticks_ms()
        dt = timing.ticks_diff(now, self.last)
        self.last = now
        # Freeze the motion across long pauses without freezing the RTC.
        if dt < 0 or dt > 250:
            dt = 0
        self.elapsed = (self.elapsed + dt) % self.PERIOD
        self._advance(dt)
        return True, self.delay, self.frame

    def draw_corner_clock(self, utc):
        # Each scene rebuilds the whole RGB buffer on the next get().
        if self.xres < 16 or self.yres < 12:
            return
        minute = local_seconds(utc) // 60
        if minute != self.minute:
            from core.helpers import digits_5x3
            for pair in range(2):
                value = minute // 60 if pair == 0 else minute % 60
                left, right = digits_5x3[value // 10], digits_5x3[value % 10]
                for y in range(5):
                    a, b = left[y], right[y]
                    self.rows[5 * pair + y] = (a[0] | (a[1] << 1) | (a[2] << 2) |
                                               (b[0] << 4) | (b[1] << 5) | (b[2] << 6))
            self.minute = minute
        self._draw_digits()

    @micropython.viper
    def _draw_digits(self):
        frame = ptr8(self.frame)
        rows = ptr8(self.rows)
        width = int(self.xres)
        height = int(self.yres)
        # One dark LED separates each pair of digits from the moving grid.
        for pair in range(2):
            for y in range(6):
                row = y - pair
                bits = 0
                if 0 <= row < 5:
                    bits = int(rows[5 * pair + row]) << pair
                for x in range(8):
                    col = x + pair * (width - 8)
                    pos = (col * height + y + pair * (height - 6)) * 3
                    if bits & (1 << x):
                        frame[pos] = 255 if pair else 172
                        frame[pos + 1] = 191 if pair else 225
                        frame[pos + 2] = 56 if pair else 255
                    else:
                        frame[pos] = 0
                        frame[pos + 1] = 0
                        frame[pos + 2] = 0
