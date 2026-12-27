"""A three-axis light sculpture that opens into a moving ring tunnel."""
import math
from array import array

from core.flight import Flight
from core.native import micropython, ptr8, ptr16


def _ease(value):
    if value <= 0:
        return 0.0
    if value >= 1:
        return 1.0
    return value * value * (3 - 2 * value)


class Pulsar(Flight):
    PERIOD = 16000
    # Orbit radius in LEDs, rotation, tilt phase, tunnel depth, light color.
    RINGS = (
        (6.90, 2, 0.10, 0.84, 0x18EBFF),
        (6.05, -2, 1.13, 0.64, 0xFF258E),
        (5.10, 3, 2.17, 0.44, 0xFFA417),
        (0.00, -2, 0.50, 0.24, 0x8750FF),
        (0.00, 3, 0.75, 0.04, 0x25FF98),
    )

    def __init__(self, xres, yres, delay=0.012):
        super().__init__(xres, yres, delay)
        self.depth = bytearray(xres * yres)
        self.sine = array('h')
        for i in range(64):
            self.sine.append(int(1024 * math.sin(i * math.pi / 32)))
        self.scale = min(xres, yres) / 16
        self.spin = 0

    def effect_state(self):
        if self.elapsed < 7600 or self.elapsed >= 15300:
            return 'portal'
        if self.elapsed < 9600:
            return 'opening'
        return 'flying' if self.elapsed < 13400 else 'closing'

    def trigger_effect(self):
        # Keep the rotation phase so the portal opens from the current pose.
        self.elapsed = 7600

    def _advance(self, dt):
        self.spin = (self.spin + dt) % self.PERIOD
        self._scene(self.elapsed, self.spin)

    def _scene(self, ms, spin=None):
        if spin is None:
            spin = ms
        angle = spin * (2 * math.pi / self.PERIOD)
        # Tilt the orbits face-on, fly through two cycles, then unfold them.
        fold = _ease((ms - 7600) / 2000) * _ease((15300 - ms) / 1900)
        flight = _ease((ms - 9200) / 4600) * 2
        pulse = math.sin(angle * 10)
        unit = 64 * self.scale
        sway = (.31 + 1.46 * fold) * unit
        cx = (self.xres - 1) * 32 + int(sway * math.sin(3 * angle))
        cy = (self.yres - 1) * 32 + int(sway * math.cos(4 * angle))
        size = (1.63 + .29 * pulse) * (1 - .72 * fold)
        self._core(cx, cy, int(size * size * 64 * self.scale * self.scale), int(256 * fold))

        for j in range(5 if fold > 0 else 3):
            orbit, turns, offset, start, color = self.RINGS[j]
            phase = start + flight
            phase -= int(phase)
            fade = _ease(phase * 6) * _ease((1 - phase) * 9)
            power = (1 - fold if orbit else 0) + fade * fold
            if power < .02:
                continue
            # The tunnel's far end moves more than its near rim.
            move = phase * fold
            ox = int(cx + ((self.xres - 1) * 32 - cx) * move)
            oy = int(cy + ((self.yres - 1) * 32 - cy) * move)
            radius = (orbit * (1 - fold) + (1 + phase * (5.4 + 6 * phase)) * fold) * unit
            azimuth = turns * angle + offset + .25 * math.sin(3 * angle)
            tilt = (1.16 + .76 * math.sin((j + 2) * angle + j * math.pi)) * (1 - fold)
            dx, dy = math.cos(azimuth), math.sin(azimuth)
            minor = radius * math.cos(tilt)
            head = (spin * (j + 4) // 250 + 13 * j) & 63
            self._orbit(ox, oy, int(radius * dx), int(radius * dy),
                        int(-minor * dy), int(minor * dx), int(radius * math.sin(tilt)),
                        int(unit * 27), color, int(power * 255), head, int(fold * 256))

    @micropython.viper
    def _core(self, cx: int, cy: int, radius2: int, fold: int):
        frame = ptr8(self.frame)
        depth = ptr8(self.depth)
        width = int(self.xres)
        height = int(self.yres)
        for x in range(width):
            dx = x * 64 - cx
            for y in range(height):
                dy = y * 64 - cy
                d = (dx * dx + dy * dy) >> 6
                pixel = x * height + y
                pos = pixel * 3
                depth[pixel] = 0
                # Warm core with a white center and a soft, amber falloff.
                edge = radius2 - d
                if edge >= 0:
                    depth[pixel] = 255 if d < (radius2 >> 1) else 174
                    green = 180 + (edge >> 1)
                    if green > 255:
                        green = 255
                    blue = 65 + edge
                    if blue > 255:
                        blue = 255
                    frame[pos] = 255
                    frame[pos + 1] = green
                    frame[pos + 2] = blue
                else:
                    light = (12288 // (56 - edge)) - 9
                    if light < 0:
                        light = 0
                    frame[pos] = light
                    frame[pos + 1] = light >> 2
                    frame[pos + 2] = (light * fold) >> 8

    @micropython.viper
    def _orbit(self, cx: int, cy: int, ux: int, uy: int, vx: int, vy: int, vz: int,
               camera: int, color: int, power: int, head: int, fold: int):
        frame = ptr8(self.frame)
        depth = ptr8(self.depth)
        sine = ptr16(self.sine)
        width = int(self.xres)
        height = int(self.yres)
        red, green, blue = color >> 16, (color >> 8) & 255, color & 255
        for i in range(64):
            # Two rotated perpendicular axes in Q6, parameterized by Q10 sin/cos.
            u = (int(sine[(i + 16) & 63]) ^ 32768) - 32768
            v = (int(sine[i]) ^ 32768) - 32768
            z = (v * vz) >> 10
            px = cx + ((((u * ux + v * vx) >> 10) * camera) // (camera - z))
            py = cy + ((((u * uy + v * vy) >> 10) * camera) // (camera - z))
            x0, y0 = px >> 6, py >> 6
            # Two traveling glints on each hoop. Break the tunnel rims into arcs.
            trail = (head - i) & 31
            glint = 0
            if trail < 6:
                glint = (6 - trail) * 35
            elif trail > 29:
                glint = (trail - 29) * 46
            distance = (56 * z) // (vz + 94)
            shade = 193 + distance + ((fold * 47) >> 8)
            if (trail & 15) > 10:
                shade -= (fold * 194) >> 8
            shade = (shade * power) >> 8
            glint = (glint * power) >> 8
            r = ((red * shade) >> 8) + glint
            g = ((green * shade) >> 8) + glint
            b = ((blue * shade) >> 8) + glint
            if r > 255:
                r = 255
            if g > 255:
                g = 255
            if b > 255:
                b = 255
            # Subpixel coverage and depth share a byte. A point on the edge
            # must not hide a fully lit point just behind it.
            for a in range(4):
                x = x0 + (a & 1)
                y = y0 + (a >> 1)
                if x < 0 or y < 0 or x >= width or y >= height:
                    continue
                dx = px - x * 64
                dy = py - y * 64
                coverage = 256 - (((dx * dx + dy * dy) * 19) >> 8)
                if coverage <= 0:
                    continue
                pixel = x * height + y
                rank = 73 + distance + ((coverage * power) >> 9)
                if rank <= int(depth[pixel]):
                    continue
                depth[pixel] = rank
                pos = pixel * 3
                frame[pos] = (r * coverage) >> 8
                frame[pos + 1] = (g * coverage) >> 8
                frame[pos + 2] = (b * coverage) >> 8
