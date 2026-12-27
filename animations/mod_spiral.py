"""One rotating violet-to-rose ribbon, matching the gallery's polar spiral."""
import math

from core.flight import Flight
from core.native import micropython, ptr8


class Spiral(Flight):
    PERIOD = 3142  # 2 radians/second, as in the gallery.

    def __init__(self, xres, yres, delay=.024):
        super().__init__(xres, yres, delay)
        # One byte of angular phase and one of radial hue per LED. Do the
        # trigonometry once, using the exact same centre and aperture as the tile.
        self.polar = bytearray(2 * xres * yres)
        scale = 8 / min(xres, yres)
        for x in range(xres):
            dx = (2 * x + 1 - xres) * scale
            for y in range(yres):
                dy = (2 * y + 1 - yres) * scale
                d = math.sqrt(dx * dx + dy * dy)
                i = 2 * (x * yres + y)
                angle = 1.45 * d - math.atan2(dy, dx) + 8
                self.polar[i] = int(angle * (128 / math.pi) + .5) & 255
                self.polar[i + 1] = int(d * 10 + .5) if d < 7.7 else 255

    def _advance(self, dt):
        self._render((self.elapsed * 256 + self.PERIOD // 2) // self.PERIOD)

    @micropython.viper
    def _render(self, phase: int):
        frame = ptr8(self.frame)
        polar = ptr8(self.polar)
        for i in range(int(len(self.polar)) // 2):
            pos = i * 3
            angle = (int(polar[2 * i]) + phase) & 255
            hue = int(polar[2 * i + 1])
            # 2.8 radians of ribbon, with a circular outer boundary.
            if hue == 255 or angle >= 114:
                frame[pos] = 0
                frame[pos + 1] = 0
                frame[pos + 2] = 0
                continue
            # HSL(280 + 10*d, 94%, 74% - 10%*angle_in_radians).
            # Only red and blue trade places as the dominant channel at 300°.
            light = 189 - ((angle * 160 + 128) >> 8)
            half = light if light < 128 else 255 - light
            half = (half * 241 + 128) >> 8
            high = light + half
            red = high
            blue = high
            if hue < 20:
                red -= ((20 - hue) * half + 15) // 30
            else:
                blue -= ((hue - 20) * half + 15) // 30
            frame[pos] = red
            frame[pos + 1] = light - half
            frame[pos + 2] = blue
