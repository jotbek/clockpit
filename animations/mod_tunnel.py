"""A moving camera inside a curved neon tube with perspective-correct grid lines."""
import math
from array import array

from core.flight import Flight
from core.native import micropython, ptr8, ptr16


class Tunnel(Flight):
    PERIOD = 32000

    def __init__(self, xres, yres, delay=0.012):
        super().__init__(xres, yres, delay)
        # 33 projected cross-sections at half-LED intervals, Q6 centers.
        self.centers = array('h', bytes(33 * 4))
        self.angles = bytearray(129)
        for i in range(129):
            self.angles[i] = int(.5 + math.atan(i / 128) * 512 / math.pi)
        self.boost_ms = 4000

    def effect_state(self):
        return 'boost' if self.boost_ms >= 4000 else 'boosting'

    def trigger_effect(self):
        self.boost_ms = 0

    def _advance(self, dt):
        if self.boost_ms < 4000:
            self.boost_ms = min(4000, self.boost_ms + dt)
        self._scene(self.elapsed)

    def section(self):
        ms = self.elapsed
        if ms < 6000 or ms >= 30700:
            return 'neon'
        if ms < 13800:
            return 'helix'
        return 'gates' if ms < 21600 else 'stars'

    def _scene(self, ms):
        angle = ms * (2 * math.pi / self.PERIOD)
        # Bank into the next curve while the near wall is still turning out.
        bend = math.sin(4 * angle + .43) * 2.85 + .48 * math.sin(3 * angle)
        rise = math.cos(5 * angle) * 1.65 - .34 * bend
        bow = math.sin(6 * angle + .42)
        self._path(int(bend * 64), int(rise * 64), int(-19 * rise * bow), int(19 * bend * bow))
        # Smooth acceleration through the long bend. Wrap on a grid boundary.
        burst = max(0.0, min(1.0, (ms - 21500) / 8200))
        burst = burst * burst * (3 - 2 * burst)
        travel = int(256 * (40 * ms / self.PERIOD + 8 * burst))
        roll = int(2048 * ms / self.PERIOD + 52 * math.sin(6 * angle))
        twist = int(12 * math.sin(4 * angle) + 7)
        # A manual burst adds exactly one four-rib texture period. The last
        # frame flows straight back into ordinary flight without a phase jump.
        gain = 0
        if self.boost_ms < 4000:
            s = self.boost_ms / 4000
            travel += int(1024 * s * s * (3 - 2 * s))
            gain = int(1020 * s * (1 - s))
        # Each wall material fades through the same underlying neon grid.
        stage = strength = 0
        if 6000 <= ms < 13800:
            stage, strength = 1, min(ms - 6000, 13800 - ms)
        elif 13800 <= ms < 21600:
            stage, strength = 2, min(ms - 13800, 21600 - ms)
        elif 21600 <= ms < 30700:
            stage, strength = 3, min(ms - 21600, 30700 - ms)
        self._render(travel, roll, twist, gain, stage, min(256, strength // 5))

    @micropython.viper
    def _path(self, bx: int, by: int, ax: int, ay: int):
        centers = ptr16(self.centers)
        for i in range(33):
            k = 24 - i
            if k < 0:
                k = 0
            bend = k * k * (72 - 2 * k)
            arc = 96 * k * (24 - k)
            centers[i * 2] = ((bx * bend + ax * arc) // 13824) & 65535
            centers[i * 2 + 1] = ((by * bend + ay * arc) // 13824) & 65535

    @micropython.viper
    def _render(self, travel: int, roll: int, twist: int, gain: int, stage: int, blend: int):
        frame = ptr8(self.frame)
        centers = ptr16(self.centers)
        angles = ptr8(self.angles)
        width = int(self.xres)
        height = int(self.yres)
        size = width if width < height else height
        for x in range(width):
            px = ((2 * x + 1 - width) * 512) // size
            for y in range(height):
                py = ((2 * y + 1 - height) * 512) // size
                pos = (x * height + y) * 3
                frame[pos] = 0
                frame[pos + 1] = 0
                frame[pos + 2] = 0
                if px < -1024 or px > 1024 or py < -1024 or py > 1024:
                    continue
                # A ray intersects the tube between two nested projected circles.
                # Interpolate the signed squared distances for subpixel motion.
                lo = 0
                hi = 32
                for j in range(5):
                    mid = (lo + hi) >> 1
                    dx = px - ((int(centers[mid * 2]) ^ 32768) - 32768)
                    dy = py - ((int(centers[mid * 2 + 1]) ^ 32768) - 32768)
                    if dx * dx + dy * dy > (mid * mid << 10):
                        lo = mid
                    else:
                        hi = mid
                lx = px - ((int(centers[lo * 2]) ^ 32768) - 32768)
                ly = py - ((int(centers[lo * 2 + 1]) ^ 32768) - 32768)
                hx = px - ((int(centers[hi * 2]) ^ 32768) - 32768)
                hy = py - ((int(centers[hi * 2 + 1]) ^ 32768) - 32768)
                d0 = lx * lx + ly * ly - (lo * lo << 10)
                d1 = hx * hx + hy * hy - (hi * hi << 10)
                if d1 > 0 or d0 <= d1:
                    continue
                mix = (d0 << 5) // (d0 - d1)
                radius = (lo << 5) + mix
                if radius < 102:
                    continue
                dx = lx + (((hx - lx) * mix) >> 5)
                dy = ly + (((hy - ly) * mix) >> 5)
                xx = dx if dx >= 0 else 0 - dx
                yy = dy if dy >= 0 else 0 - dy
                if xx >= yy:
                    if xx == 0:
                        continue
                    a = int(angles[(yy << 7) // xx])
                else:
                    a = 256 - int(angles[(xx << 7) // yy])
                if dx < 0:
                    a = 512 - a
                if dy < 0:
                    a = 1024 - a
                # Perspective maps equally spaced ribs to inverse radius.
                z = 190464 // radius
                u = a + roll + ((z * twist) >> 8)
                v = z + travel
                edge = ((u + 64) & 127) - 64
                if edge < 0:
                    edge = 0 - edge
                rail = 255 - ((edge * radius) // 25)
                if rail < 0:
                    rail = 0
                line = ((v + 128) & 255) - 128
                if line < 0:
                    line = 0 - line
                rib = 255 - ((line << 8) // (16 + ((z * 31) // radius)))
                if rib < 0:
                    rib = 0
                # Fade distant geometry into the opening instead of aliasing.
                fog = (radius - 102) * 13 >> 3
                if fog > 255:
                    fog = 255
                rail = (rail * fog) >> 8
                rib = (rib * fog) >> 8
                wall = (fog * (58 - ((v & 255) * 3 >> 4))) >> 8
                spec = (rail * rib) >> 7
                r = (wall >> 2) + spec
                g = spec
                b = wall + rib + rail
                if (v + 128) & 512:
                    r += (rib * 5 >> 2) + (wall >> 1)
                    g += rib >> 3
                else:
                    g += (rib * 5 >> 2) + (wall >> 1)
                    r += rib >> 3
                if (u + 64) & 128:
                    r += rail >> 1
                    g += rail >> 3
                else:
                    g += rail >> 1
                    r += rail >> 3
                if stage:
                    if stage == 1:
                        # Two pairs of helical strips winding around the wall.
                        helix = a - roll + ((z * 61) >> 8)
                        band = ((helix + 128) & 255) - 128
                        if band < 0:
                            band = 0 - band
                        glow = 286 - ((band * radius) // 88)
                        if glow < 0:
                            glow = 0
                        glow = (glow * fog) >> 8
                        tip = (glow * rib) >> 8
                        cr = tip + (rib >> 3)
                        cg = tip + (wall >> 1)
                        cb = wall + (glow >> 1) + (rib * 3 >> 2)
                        if (helix + 128) & 256:
                            cr += glow
                            cg += glow >> 2
                        else:
                            cg += glow
                            cb += glow >> 1
                    elif stage == 2:
                        # The polar radius of a square is proportional to
                        # sec(angle). Approximate it within each quadrant.
                        side = ((a + roll + 128) & 255) - 128
                        corner = (side * side * 7) >> 10
                        gate = ((z * (256 + corner)) >> 8) + travel
                        stripe = ((gate + 128) & 255) - 128
                        if stripe < 0:
                            stripe = 0 - stripe
                        light = 283 - ((stripe << 8) // (21 + ((z * 32) // radius)))
                        if light < 0:
                            light = 0
                        light = (light * fog) >> 8
                        glint = (light * corner) >> 7
                        cr = light + glint + wall
                        cg = glint + (rail >> 2)
                        cb = (rail >> 1) + wall + glint
                        if (gate + 128) & 256:
                            cg += (light * 3) >> 2
                        else:
                            cb += light >> 1
                    else:
                        # Stagger the streaks in depth. Bright tips race toward
                        # the camera while the tails point to the vanishing point.
                        theta = (a + (roll >> 1)) & 1023
                        slot = theta >> 6
                        phase = (z + travel + slot * 377 + slot * slot * 71) & 1023
                        axis = (theta & 63) - 32
                        if axis < 0:
                            axis = 0 - axis
                        ray = 282 - ((axis * radius) // 36)
                        if ray < 0:
                            ray = 0
                        glow = 440 - (phase * 3 >> 2)
                        if phase > 930:
                            glow = (phase - 930) * 4
                        if glow < 0:
                            glow = 0
                        star = (((glow * ray) >> 8) * fog) >> 8
                        white = star - 185
                        if white < 0:
                            white = 0
                        cr = white + (star if slot & 2 else star >> 2) + (rib >> 3)
                        cg = white + (star if slot & 1 else star >> 1) + (rib >> 3)
                        cb = star + (wall >> 1) + (rib >> 1)
                    r += ((cr - r) * blend) >> 8
                    g += ((cg - g) * blend) >> 8
                    b += ((cb - b) * blend) >> 8
                if gain:
                    # Shift from cold rails to gold and white as speed rises.
                    r += (gain * (rail + rib + wall)) >> 8
                    g += (gain * (rail + (rib >> 1))) >> 8
                    b -= (gain * b) >> 9
                if r > 255:
                    r = 255
                if g > 255:
                    g = 255
                if b > 255:
                    b = 255
                frame[pos] = r
                frame[pos + 1] = g
                frame[pos + 2] = b
