"""Sample successful LED writes for the authenticated, opt-in panel preview."""
import sys
import time
from core.localtime import local_seconds
from core.timing import ticks_ms, ticks_diff

if sys.implementation.name == 'micropython':
    import binascii

    def encode(data):
        return binascii.b2a_base64(data, False)  # No trailing newline or extra copy.
else:
    from base64 import b64encode as encode


class FrameFeed:
    # Keep a rolling fraction of a second, even for animations faster than Wi-Fi.
    # The most recent entry always matches the last successful hardware write.
    CAPACITY = 5
    INTERVAL_MS = 75

    def __init__(self, pixels):
        self.pixels, self.buf = pixels, pixels.buf
        self.ORDER, self.bpp = pixels.ORDER, pixels.bpp
        self.frames = [bytearray(len(self.buf)) for _ in range(self.CAPACITY)]
        self.times = [0] * self.CAPACITY
        self.ids = [0] * self.CAPACITY
        self.head, self.count, self.sequence = -1, 0, 0

    def write(self):
        self.pixels.write()
        now = ticks_ms()
        if self.count < 2 or ticks_diff(self.times[self.head], self.times[self.head - 1]) >= self.INTERVAL_MS:
            self.head = (self.head + 1) % self.CAPACITY
            self.count = min(self.CAPACITY, self.count + 1)
        self.sequence = (self.sequence + 1) & 0x1fffffff
        self.frames[self.head][:] = self.buf
        self.times[self.head] = now
        self.ids[self.head] = self.sequence

    def snapshot(self, after=None):
        # Send only the newest frame on first connect, after a restart or if
        # the viewer fell behind. Keep byte order native to avoid per-LED work.
        n = min(1, self.count)
        if after and len(after) <= 9 and after.isdigit():
            previous = int(after)
            if 0 <= self.sequence - previous <= 120:
                n = 0
                while n < self.count and self.ids[self.head - n] > previous:
                    n += 1
        result = []
        for i in range(self.head - n + 1, self.head + 1):
            elapsed = ticks_diff(self.times[i], self.times[i - 1]) if result else 0
            result.append((elapsed, encode(self.frames[i]).decode()))
        return {'seq': self.sequence, 'order': self.ORDER[:3], 'frames': result}


class LiveController:
    """Extend the regular controller without changing the recovery server."""
    def __init__(self, manager, pixels):
        self.manager = manager
        self.controller = manager.controller
        self.app = self.controller.app
        self.feed = FrameFeed(pixels)

    def control(self, data):
        return self.controller.control(data)

    def status(self):
        info = self.controller.status()
        info['clock_seconds'] = local_seconds(time.gmtime())
        client = self.manager.server.client
        if (client is not None and client.method == 'GET' and client.path == '/api/status'
                and client.query.get('live') == '1'):
            info['screen'] = self.feed.snapshot(client.query.get('after'))
        return info


def flush_status(server):
    # A slow renderer may have no sleep between frames. Give a ready status
    # reply a bounded burst of nonblocking writes. Yield on backpressure.
    client = server.client
    if client is None or client.path != '/api/status' or not client.sending:
        return
    # Each partial send slices the remaining buffer. Use views so a 6 KiB
    # response does not produce tens of KiB of short-lived byte copies.
    if isinstance(client.pending, bytes):
        client.pending = memoryview(client.pending)
    for _ in range(16):
        before = len(client.pending)
        server.poll()
        if client.closed or len(client.pending) == before:
            break
