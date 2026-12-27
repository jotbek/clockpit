from core.native import micropython, ptr8


class MatrixDisplay:
    """Keep a bounded unscaled base so brightness changes preserve sparse pixels."""

    def __init__(self, pixels, xres, yres):
        if pixels.bpp != 3:
            raise ValueError('Clockpit requires RGB NeoPixels')
        self.pixels = pixels
        self.buf = pixels.buf
        self.xres = xres
        self.yres = yres
        self.red, self.green, self.blue = pixels.ORDER[:3]
        if sorted((self.red, self.green, self.blue)) != [0, 1, 2]:
            raise ValueError('Invalid RGB channel order')
        self.size = xres * yres * 3
        if xres < 1 or yres < 1 or len(self.buf) != self.size:
            raise ValueError('Pixel buffer does not match the matrix')
        self.base = bytearray(self.size)
        self.overlay_backup = None

    def map_pixel(self, x, y):
        return y * self.xres + (x if y & 1 else self.xres - 1 - x)

    def light(self, x, y, r, g, b, brightness, remember=True):
        if not (0 <= x < self.xres and 0 <= y < self.yres):
            return
        offset = self.map_pixel(x, y) * 3
        buf = self.buf
        if remember:
            self.base[offset + self.red] = r
            self.base[offset + self.green] = g
            self.base[offset + self.blue] = b
        buf[offset + self.red] = r * brightness // 255
        buf[offset + self.green] = g * brightness // 255
        buf[offset + self.blue] = b * brightness // 255

    def clear(self):
        buf = self.buf
        for i in range(len(buf)):
            buf[i] = 0
            self.base[i] = 0

    def set_brightness(self, brightness):
        self._check(self.base, brightness)
        self._rescale(brightness)

    def _check(self, frame, brightness):
        # Viper pointer operations do not perform bounds checks.
        if (len(frame) != self.size or len(self.buf) != self.size or len(self.base) != self.size
                or not isinstance(brightness, int) or not 0 <= brightness <= 255):
            raise ValueError('Invalid RGB frame or brightness')

    @micropython.viper
    def _rescale(self, brightness: int):
        buf = ptr8(self.buf)
        base = ptr8(self.base)
        for i in range(int(self.size)):
            v = int(base[i]) * brightness
            buf[i] = (v + 1 + (v >> 8)) >> 8

    def apply(self, full_frame, changes, brightness):
        if not full_frame:
            for x, y, color in changes:
                self.light(x, y, color[0], color[1], color[2], brightness)
            return bool(changes)
        if isinstance(changes, (bytes, bytearray)):
            self._check(changes, brightness)
            self._blit(changes, brightness, 0)
        else:
            # Legacy modules can still supply an array of RGB triples.
            for x in range(self.xres):
                for y in range(self.yres):
                    r, g, b = changes[x][y]
                    self.light(x, y, r, g, b, brightness)
        return True

    def show_overlay(self, clock_frame, brightness):
        if not isinstance(clock_frame, (bytes, bytearray)):
            raise ValueError('Expected a packed RGB clock')
        self._check(clock_frame, brightness)
        # At most 60 border + 60 digit pixels. Keep sparse backgrounds intact,
        # including when the output device fails or an oversized clock arrives.
        if self.overlay_backup is None:
            self.overlay_backup = bytearray(120 * 3)
        try:
            if not self._blit(clock_frame, brightness, 1):
                raise ValueError('Too many clock pixels')
            self.pixels.write()
        finally:
            self._blit(clock_frame, brightness, 2)

    @micropython.viper
    def _blit(self, raw, brightness: int, operation: int) -> int:
        # 0 = full frame, 1 = temporary overlay, 2 = restore previous output.
        source = ptr8(raw)
        buf = ptr8(self.buf)
        base = ptr8(self.base)
        backup = base
        capacity = 0
        if operation:
            backup = ptr8(self.overlay_backup)
            capacity = int(len(self.overlay_backup))
        width = int(self.xres)
        height = int(self.yres)
        red = int(self.red)
        green = int(self.green)
        blue = int(self.blue)
        saved = 0
        for y in range(height):
            target = y * width * 3
            step = 3
            if (y & 1) == 0:
                target += (width - 1) * 3
                step = -3
            src = y * 3
            for x in range(width):
                r = int(source[src])
                g = int(source[src + 1])
                b = int(source[src + 2])
                src += height * 3
                pos = target
                target += step
                if operation:
                    if (r | g | b) == 0:
                        continue
                    if saved + 3 > capacity:
                        return 0
                    if operation == 2:
                        buf[pos] = backup[saved]
                        buf[pos + 1] = backup[saved + 1]
                        buf[pos + 2] = backup[saved + 2]
                        saved += 3
                        continue
                    backup[saved] = buf[pos]
                    backup[saved + 1] = buf[pos + 1]
                    backup[saved + 2] = buf[pos + 2]
                    saved += 3
                else:
                    base[pos + red] = r
                    base[pos + green] = g
                    base[pos + blue] = b
                # Exact floor(v / 255) for products of two 8-bit values.
                r *= brightness
                g *= brightness
                b *= brightness
                buf[pos + red] = (r + 1 + (r >> 8)) >> 8
                buf[pos + green] = (g + 1 + (g >> 8)) >> 8
                buf[pos + blue] = (b + 1 + (b >> 8)) >> 8
        return 1
