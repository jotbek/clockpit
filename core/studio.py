"""Short-lived 16x16 messages and indexed sprites, loaded only on demand."""
import binascii
from core.timing import ticks_ms, ticks_diff


class Clip:
    """Draw from a compact, validated packet without modifying the animation base."""

    def __init__(self, packet, feed, brightness):
        if not isinstance(packet, dict) or len(packet) != 4 or len(feed.buf) != 768:
            raise ValueError('Expected a 16x16 Studio clip.')
        self.kind = packet.get('kind')
        self.step = packet.get('step')
        self.seconds = packet.get('seconds')
        encoded = packet.get('data')
        if self.kind not in ('text', 'pixels') or type(self.seconds) is not int or (
                self.seconds not in (5, 10, 30, 60, 300)):
            raise ValueError('Invalid Studio type or duration.')
        lower = 50 if self.kind == 'text' else 180
        if type(self.step) is not int or not lower <= self.step <= 1000:
            raise ValueError('Invalid Studio speed.')
        if not isinstance(encoded, str) or not 1 <= len(encoded) <= 864 or len(encoded) % 4:
            raise ValueError('Invalid Studio data size.')
        from core.live import encode
        raw = binascii.a2b_base64(encoded.encode())
        if encode(raw).decode() != encoded:
            raise ValueError('Invalid Studio encoding.')
        if self.kind == 'text':
            # One foreground RGB triplet followed by little-endian 16-bit columns.
            if not 5 <= len(raw) <= 643 or not len(raw) % 2:
                raise ValueError('Invalid Studio columns.')
            self.size = (len(raw) - 3) // 2
            if self.size > 16 and (self.size + 16) * self.step > self.seconds * 1000:
                raise ValueError('Allow time for the complete message.')
            colors = 3
        else:
            # 16 RGB entries and up to four frames, high nibble first, row-major.
            if len(raw) not in (176, 304, 432, 560):
                raise ValueError('Invalid Studio frames.')
            self.size = (len(raw) - 48) // 128
            colors = 48
        self.data = raw
        self.colors = bytearray(colors)
        for i in range(colors):
            self.colors[i - i % 3 + feed.ORDER[i % 3]] = raw[i] * brightness // 255
        self.started = ticks_ms()
        self.last = -1

    def remaining(self):
        return max(0, self.seconds * 1000 - ticks_diff(ticks_ms(), self.started))

    def draw(self, feed):
        elapsed = ticks_diff(ticks_ms(), self.started)
        step = elapsed // self.step
        if self.kind == 'text':
            position = step % (self.size + 16) if self.size > 16 else 0
        else:
            position = step % self.size
        if position == self.last:
            return False
        if self.kind == 'text':
            self._text(feed.buf, position)
        else:
            self._pixels(feed.buf, position)
        feed.write()
        self.last = position
        return True

    def _text(self, buf, position):
        raw, color = self.data, self.colors
        start = (16 - self.size) // 2 if self.size <= 16 else 14 - position
        for x in range(16):
            col = x - start
            bits = 0
            if 0 <= col < self.size:
                i = 3 + col * 2
                bits = raw[i] | (raw[i + 1] << 8)
            for y in range(16):
                out = (16 * y + (x if y & 1 else 15 - x)) * 3
                if bits & 1:
                    buf[out] = color[0]
                    buf[out + 1] = color[1]
                    buf[out + 2] = color[2]
                else:
                    buf[out] = buf[out + 1] = buf[out + 2] = 0
                bits >>= 1

    def _pixels(self, buf, position):
        raw, colors = self.data, self.colors
        start = 48 + position * 128
        for pixel in range(256):
            pair = raw[start + (pixel >> 1)]
            src = ((pair & 15) if pixel & 1 else (pair >> 4)) * 3
            out = (pixel if pixel & 16 else pixel ^ 15) * 3
            buf[out] = colors[src]
            buf[out + 1] = colors[src + 1]
            buf[out + 2] = colors[src + 2]
