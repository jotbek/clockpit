"""Sample successful LED writes for the authenticated, opt-in panel preview."""
import sys
import time
from core.localtime import local_seconds
from core.native import micropython, ptr8
from core.timing import ticks_ms, ticks_diff

if sys.implementation.name == 'micropython':
    import binascii

    def encode(data):
        return binascii.b2a_base64(data, False)  # No trailing newline or extra copy.
else:
    from base64 import b64encode as encode


@micropython.viper
def _nibbles(frame, scratch) -> int:
    # Opt-in preview only. A recent brighter frame may still be in the ring
    # after dimming the display. Never truncate even one of its channels.
    size = int(len(scratch))
    if int(len(frame)) != size * 2:
        return 0
    src = ptr8(frame)
    dst = ptr8(scratch)
    for i in range(size):
        a = int(src[i * 2])
        b = int(src[i * 2 + 1])
        if (a | b) > 15:
            return 0
        dst[i] = (a << 4) | b
    return 1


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

    def snapshot(self, after=None, pack=False):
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
        scratch = bytearray(len(self.buf) // 2) if pack and n else None
        for i in range(self.head - n + 1, self.head + 1):
            elapsed = ticks_diff(self.times[i], self.times[i - 1]) if result else 0
            frame = self.frames[i]
            if scratch is not None and _nibbles(frame, scratch):
                result.append((elapsed, encode(scratch).decode(), 4))
            else:
                result.append((elapsed, encode(frame).decode()))
        return {'seq': self.sequence, 'order': self.ORDER[:3], 'frames': result}


class LiveController:
    """Extend the regular controller without changing the recovery server."""
    def __init__(self, manager, pixels):
        self.manager = manager
        self.controller = manager.controller
        self.app = self.controller.app
        self.feed = FrameFeed(pixels)
        self.clip = self.previous = None
        self.redraw = False

    def control(self, data):
        if 'effect' in data:
            target = self._effect_target()
            name = data['effect']
            if (len(data) != 1 or target is None or name not in ('portal', 'boost')
                    or name != target.effect_state()):
                raise ValueError('This effect is not ready.')
            target.trigger_effect()
            return
        if 'studio' not in data:
            self.controller.control(data)
            self.redraw = True
            self.end_clip(restore=False)
            return
        if len(data) != 1:
            raise ValueError('Send a Studio clip separately.')
        if data['studio'] is None:
            self.end_clip()
            return
        if self.manager.paused or not self.app.intense:
            raise ValueError('Resume playback and set brightness above zero first.')
        # Leave room for the compiler before the first on-demand import.
        if self.clip is None and sys.implementation.name == 'micropython':
            import gc
            gc.collect()
        from core.studio import Clip
        try:
            clip = Clip(data['studio'], self.feed, self.app.intense)
        except Exception:
            if self.clip is None:
                self._unload_studio()
            raise
        if self.clip is None:
            self.previous = bytes(self.feed.frames[self.feed.head] if self.feed.count else self.feed.buf)
        self.clip = clip
        self.play_clip()

    def _unload_studio(self):
        if sys.implementation.name == 'micropython':
            from core.loading import unload_module
            unload_module('core.studio')

    def end_clip(self, restore=True):
        if self.clip is None:
            return
        if restore:
            self.feed.buf[:] = self.previous
            self.feed.write()
        # Restore the unoverlaid, scaled buffer for sparse animation updates.
        self.app.display.set_brightness(self.app.intense)
        if not restore:
            self.feed.write()
        self.clip = self.previous = None
        self._unload_studio()

    def play_clip(self):
        if self.clip is None:
            return False
        if self.manager.paused or not self.clip.remaining():
            self.end_clip()
            return False
        if self.clip.draw(self.feed) and not self.manager.preview:
            self.manager.frame_done()
        return True

    def animation_delay(self, seconds, watchdog):
        # A long animation delay must not swallow the start of a new message.
        if seconds <= .04:
            self.manager.sleep(seconds, watchdog)
            return
        start = ticks_ms()
        self.redraw = False
        duration = remaining = int(seconds * 1000)
        while remaining > 0 and not self.redraw and self.clip is None and not self.manager.paused:
            self.manager.sleep(min(20, remaining) / 1000, watchdog)
            remaining = duration - ticks_diff(ticks_ms(), start)

    def _effect_target(self):
        if self.manager.paused or self.clip is not None or not self.app.intense:
            return None
        module = self.app.modules[self.app.selected_module][0]
        if module in ('animations.mod_pulsar', 'animations.mod_tunnel'):
            active = getattr(self.app, 'current_module', None)
            if hasattr(active, 'effect_state') and hasattr(active, 'trigger_effect'):
                return active
        return None

    def status(self):
        info = self.controller.status()
        info['clock_seconds'] = local_seconds(time.gmtime())
        target = self._effect_target()
        if target is not None:
            info['effect'] = target.effect_state()
            if hasattr(target, 'section'):
                info['section'] = target.section()
        clip = self.clip
        info['studio'] = {'kind': clip.kind, 'seconds': clip.seconds,
                          'left': (clip.remaining() + 999) // 1000} if clip else None
        if clip and (clip.size == 1 or (clip.kind == 'text' and clip.size <= 16)):
            info['fps'] = info['render_ms'] = None
        client = self.manager.server.client
        if (client is not None and client.method == 'GET' and client.path == '/api/status'
                and client.query.get('live') == '1'):
            pack = client.query.get('pack') == '4' and self.app.intense <= 15
            info['screen'] = self.feed.snapshot(client.query.get('after'), pack)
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
