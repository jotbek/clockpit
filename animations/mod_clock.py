import random
import time
from core import helpers
from core.localtime import day_of_week, is_dst_poland
from core.native import micropython, ptr8, ptr16
from array import array


class Clock:
    hh_color = helpers.colors_rgb['blue']
    mm_color = helpers.colors_rgb['green']
    fading = 2
    r_frame = g_frame = b_frame = 120
    r_delta = g_delta = b_delta = -1

    def __init__(self, xres, yres):
        if xres < 16 or yres < 16:
            raise ValueError('The clock requires a 16 by 16 display')
        self.xres = xres
        self.yres = yres
        self.frame = bytearray(xres * yres * 3)
        self.pointer_colors = bytearray(60 * 3)
        self.pointer = array('H')
        for x in range(7, 16):
            self.pointer.append(x * yres)
        for y in range(1, 16):
            self.pointer.append(15 * yres + y)
        for x in range(14, -1, -1):
            self.pointer.append(x * yres + 15)
        for y in range(14, -1, -1):
            self.pointer.append(y)
        for x in range(1, 7):
            self.pointer.append(x * yres)
        self.time_h = self.time_m = -1
        self.time_s = 0
        self.dst_hour = -1
        self.utc_offset = 1

    # Keep the existing helpers available to callers; DayCycle shares the rules.
    def is_dst_poland(self, year, month, day, hour):
        return is_dst_poland(year, month, day, hour)

    def day_of_week(self, year, month, day):
        return day_of_week(year, month, day)

    def _number(self, number, color, x_shift, y_shift):
        for n in range(2):
            digit = number // 10 if n == 0 else number % 10
            glyph = helpers.digits_5x3[digit]
            for x in range(3):
                for y in range(5):
                    offset = ((x_shift + n * 4 + x) * self.yres + y_shift + y) * 3
                    if glyph[y][x]:
                        self.frame[offset] = color[0]
                        self.frame[offset + 1] = color[1]
                        self.frame[offset + 2] = color[2]
                    else:
                        self.frame[offset] = self.frame[offset + 1] = self.frame[offset + 2] = 0

    def get(self):
        lt = time.localtime()
        # Cache DST calculation, but refresh at the transition hour too.
        stamp = ((lt[0] * 13 + lt[1]) * 32 + lt[2]) * 24 + lt[3]
        if stamp != self.dst_hour:
            self.utc_offset = 2 if self.is_dst_poland(lt[0], lt[1], lt[2], lt[3]) else 1
            self.dst_hour = stamp
        hour = (lt[3] + self.utc_offset) % 24
        minute = lt[4]
        self.time_s = lt[5]
        if hour != self.time_h:
            self._number(hour, self.hh_color, 2, 2)
            self.time_h = hour
        if minute != self.time_m:
            self._number(minute, self.mm_color, 7, 9)
            self.time_m = minute
        self.draw_seconds_pointer()
        return True, 0.25, self.frame

    def draw_seconds_pointer(self):
        self.r_frame, self.r_delta = self.phase_colors(self.r_frame, self.r_delta)
        self.g_frame, self.g_delta = self.phase_colors(self.g_frame, self.g_delta)
        self.b_frame, self.b_delta = self.phase_colors(self.b_frame, self.b_delta)
        self._border(self.time_s % 60)

    @micropython.viper
    def _border(self, second: int):
        # Fade and project the seconds trail in one pass, also for clock overlays.
        colors = ptr8(self.pointer_colors)
        frame = ptr8(self.frame)
        offsets = ptr16(self.pointer)
        previous = 59 if second == 0 else second - 1
        fade = int(self.fading)
        for i in range(60):
            dst = int(offsets[i]) * 3
            src = i * 3
            if i == second:
                r = 255
                g = 255
                b = 255
            elif i == previous:
                r = int(self.r_frame)
                g = int(self.g_frame)
                b = int(self.b_frame)
            else:
                r = int(colors[src]) - fade
                g = int(colors[src + 1]) - fade
                b = int(colors[src + 2]) - fade
                if r < 0:
                    r = 0
                if g < 0:
                    g = 0
                if b < 0:
                    b = 0
            colors[src] = frame[dst] = r
            colors[src + 1] = frame[dst + 1] = g
            colors[src + 2] = frame[dst + 2] = b

    c_delta = 5
    c_max = 128
    def phase_colors(self, col, delta):
        result_delta = delta
        result_c = col
        if random.randint(0, 100) < 5:
            if random.randint(0, 100) < 50:
                result_delta = self.c_delta
            else:
                result_delta = -self.c_delta

        res_c = result_c + result_delta
        if res_c > self.c_max - self.c_delta:
            result_delta = -self.c_delta
        elif res_c < 0:
            result_delta = self.c_delta

        return result_c + result_delta, result_delta
