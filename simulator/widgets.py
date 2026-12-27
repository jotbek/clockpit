"""Small Tk controls and the simulator's LED surface. No image library required."""
from bisect import bisect_right
from functools import lru_cache
import sys
import tkinter as tk

BG = '#0b0f16'
CARD = '#151b25'
TILE = '#202937'
EDGE = '#303d50'
INK = '#f2f6fd'
TEXT = '#cbd5e4'
MUTED = '#9aaabd'
ACCENT = '#ff8555'
MINT = '#5de2ac'
FONT = {'win32': 'Segoe UI', 'darwin': 'Helvetica Neue'}.get(sys.platform, 'sans-serif')


def font(size=14, bold=False):
    return FONT, -size, 'bold' if bold else 'normal'


def rounded(canvas, x, y, right, bottom, radius, fill, outline='', **options):
    r = min(radius, (right - x) / 2, (bottom - y) / 2)
    return canvas.create_polygon(
        x + r, y, right - r, y, right, y, right, y + r, right, bottom - r,
        right, bottom, right - r, bottom, x + r, bottom, x, bottom,
        x, bottom - r, x, y + r, x, y, smooth=True, splinesteps=8,
        fill=fill, outline=outline, **options)


class Card(tk.Canvas):
    def __init__(self, parent, pad=14):
        super().__init__(parent, width=1, height=1, bg=BG, highlightthickness=0)
        self.body = tk.Frame(self, bg=CARD)
        self.body.place(x=pad, y=pad, relwidth=1, relheight=1, width=-2*pad, height=-2*pad)
        self.bind('<Configure>', self._resize)

    def _resize(self, event):
        self.delete('all')
        rounded(self, 1, 1, event.width-1, event.height-1, 17, CARD, EDGE)


def playback_icon(canvas, kind, x, y, color):
    if kind == 'pause':
        for offset in (-5, 2):
            canvas.create_rectangle(x+offset, y-7, x+offset+4, y+7, fill=color, outline='')
    elif kind in ('next', 'prev', 'play'):
        sign = -1 if kind == 'prev' else 1
        canvas.create_polygon(x-5*sign, y-7, x+6*sign, y, x-5*sign, y+7, fill=color)
        if kind != 'play':
            canvas.create_line(x+7*sign, y-6, x+7*sign, y+6, fill=color, width=2)
    elif kind == 'step':
        canvas.create_polygon(x-2, y-6, x+6, y, x-2, y+6, fill=color)
        canvas.create_line(x-6, y-6, x-6, y+6, fill=color, width=2)
    elif kind in ('expand', 'shrink'):
        for dx in (-1, 1):
            for dy in (-1, 1):
                a, b = (7, 2) if kind == 'expand' else (2, 7)
                canvas.create_line(x+dx*b, y+dy*a, x+dx*a, y+dy*a, x+dx*a, y+dy*b,
                                   fill=color, width=2)


class Button(tk.Canvas):
    """Keyboard-focusable button with optional icon, thumbnail or press-and-hold."""
    def __init__(self, parent, text='', command=None, width=38, height=34,
                 icon='', primary=False, photos=None, size=13, hold=None, release=None):
        super().__init__(parent, width=width, height=height, bg=parent['bg'],
                         highlightthickness=0, takefocus=True, cursor='hand2')
        self.text, self.icon, self.command, self.size = text, icon, command, size
        self.primary, self.photos = primary, photos
        self.hold, self.release = hold, release
        self.active = self.hover = self.pushed = self.focused = False
        self.bind('<Configure>', lambda _e: self.paint())
        self.bind('<FocusIn>', lambda _e: self._focus(True))
        self.bind('<FocusOut>', lambda _e: self._focus(False))
        self.bind('<Enter>', lambda _e: self._hover(True))
        self.bind('<Leave>', lambda _e: self._hover(False))
        self.bind('<ButtonPress-1>', self._press)
        self.bind('<ButtonRelease-1>', self._release)
        self.bind('<Return>', self._keyboard)
        self.bind('<space>', self._keyboard)

    def update_view(self, text=None, active=None, enabled=None, icon=None):
        changed = False
        for key, value in (('text', text), ('active', active), ('icon', icon)):
            if value is not None and value != getattr(self, key):
                setattr(self, key, value)
                changed = True
        if enabled is not None and enabled != (self['state'] == 'normal'):
            self.configure(state='normal' if enabled else 'disabled', takefocus=enabled,
                           cursor='hand2' if enabled else 'arrow')
            if not enabled:
                self._cancel()
            changed = True
        if changed:
            self.paint()

    def invoke(self):
        if self['state'] == 'normal' and self.command:
            self.command()

    def _keyboard(self, event):
        self.invoke()
        return 'break'

    def _cancel(self):
        if self.pushed and self.release:
            self.release()
        self.pushed = False

    def _hover(self, inside):
        self.hover = inside
        if not inside:
            self._cancel()
        self.paint()

    def _focus(self, focused):
        self.focused = focused
        if not focused:
            self._cancel()
        self.paint()

    def _press(self, event):
        if self['state'] == 'normal':
            self.winfo_toplevel().focus_set()
            self.pushed = True
            if self.hold:
                self.hold()
            self.paint()
        return 'break'

    def _release(self, event):
        click = self.pushed and not self.hold
        self._cancel()
        self.paint()
        if click:
            self.invoke()
        return 'break'

    def paint(self):
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 3:
            return
        self.delete('all')
        fill, line, fg = TILE, EDGE, TEXT
        if self.hover:
            fill, line, fg = '#29364a', '#53647c', INK
        if self.active:
            fill, line, fg = '#382722', ACCENT, '#ffab83'
        if self.primary:
            fill = line = '#ff9d72' if self.hover else ACCENT
            fg = '#261712'
        if self.pushed:
            fill = '#dc7345' if self.primary else '#404e62'
        if self['state'] == 'disabled':
            fill, line, fg = '#1b222d', '#262f3d', '#667589'
        if self.focused:
            line = MINT
        rounded(self, 1, 1, w-1, h-1, h//2 if self.primary else 9, fill, line,
                width=2 if self.focused else 1)
        if self.icon:
            playback_icon(self, self.icon, w//2, h//2, fg)
        elif self.photos:
            photo = next((p for p in self.photos if p.width()+9 <= h and p.width()+103 <= w),
                         self.photos[-1])
            start = 10 if w >= 145 else 7
            rounded(self, start-3, (h-photo.height())//2-3, start+photo.width()+3,
                    (h+photo.height())//2+3, 5, '#0b111a')
            self.create_image(start, h//2, image=photo, anchor='w')
            left = start + photo.width() + (10 if w >= 145 else 6)
            self.create_text(left, h//2, text=self.text, anchor='w', width=w-left-4,
                             fill=INK if self.active else fg, font=font(13 if w >= 145 else 12, True))
        else:
            self.create_text(w//2, h//2, text=self.text, fill=fg, font=font(self.size, True))


class Slider(tk.Canvas):
    def __init__(self, parent, maximum, command, color=ACCENT):
        super().__init__(parent, width=72, height=30, bg=CARD, cursor='hand2',
                         highlightthickness=0, takefocus=True)
        self.maximum, self.command, self.color = maximum, command, color
        self.value = 0
        self.bind('<Configure>', self.paint)
        self.bind('<ButtonPress-1>', self._pointer)
        self.bind('<B1-Motion>', self._pointer)
        self.bind('<FocusIn>', self.paint)
        self.bind('<FocusOut>', self.paint)
        for key, delta in [('Left', -1), ('Down', -1), ('Right', 1), ('Up', 1),
                           ('Home', -maximum), ('End', maximum)]:
            self.bind('<'+key+'>', lambda _e, d=delta: self._input(self.value+d))

    def _pointer(self, event):
        self.focus_set()
        return self._input(round((event.x-10) * self.maximum / max(1, self.winfo_width()-20)))

    def _input(self, value):
        value = max(0, min(self.maximum, value))
        if self['state'] == 'normal' and value != self.value:
            self.set(value)
            self.command(value)
        return 'break'

    def set(self, value):
        if value != self.value:
            self.value = value
            self.paint()

    def paint(self, event=None):
        w, y = self.winfo_width(), self.winfo_height()//2
        if w < 22:
            return
        self.delete('all')
        x = 10 + round((w-20) * self.value / self.maximum)
        self.create_line(10, y, w-10, y, fill='#36445a', width=5, capstyle='round')
        self.create_line(10, y, x, y, fill=self.color, width=5, capstyle='round')
        self.create_oval(x-8, y-8, x+8, y+8, fill=self.color,
                         outline=INK if str(self.tk.call('focus')) == str(self) else self.color)
        self.create_oval(x-4, y-4, x+4, y+4, fill=INK, outline='')


def rgb(value):
    return '#%02x%02x%02x' % value


@lru_cache(maxsize=4096)
def led_colors(red, green, blue):
    # Same fixed response as the browser. The original bytes remain available
    # for the inspector, raw view and PNG export.
    peak = max(red, green, blue)
    if not peak:
        return '#141b25', '#1d2531', '#202835'
    level = round(206 * (peak / 255) ** .30)
    color = [level * (c/peak) ** .76 for c in (red, green, blue)]
    return tuple(rgb(tuple(min(255, round(v*scale + level*light + 6)) for v in color))
                 for scale, light in ((.73, .02), (1.10, .055), (1.2, .16)))


@lru_cache(maxsize=4096)
def _led_table(color):
    # bytes.translate needs a 256-byte table. Only the first 12 entries are
    # used by the four RGB triples in a template (gap, rim, face, center).
    shades = led_colors(*color)
    return bytes.fromhex('070a10' + ''.join(s[1:] for s in shades)).ljust(256, b'\0')


@lru_cache(maxsize=24)
def _template(width, height, raw):
    """Reusable row masks for one LED. Rounding gives at most four sizes per view."""
    if raw:
        return (b'\0\1\2' * width,) * height
    size = min(width, height)
    radius = size * .15
    gap = max(1, round(size * .045))
    layers = ((9, round(size * .23)), (6, gap + 1), (3, gap))

    def pixel(x, y):
        dx, dy = min(x + .5, width - x - .5), min(y + .5, height - y - .5)
        for start, inset in layers:
            if max(0, inset+radius-dx)**2 + max(0, inset+radius-dy)**2 <= radius**2:
                return bytes((start, start+1, start+2))
        return b'\0\1\2'

    return tuple(b''.join(pixel(x, y) for x in range(width)) for y in range(height))


class Matrix(tk.Canvas):
    """Render one replaceable GRB snapshot on a resizable, letterboxed canvas."""
    def __init__(self, parent, width, height):
        super().__init__(parent, width=1, height=1, bg='#101620', highlightthickness=0, cursor='crosshair')
        self.cols, self.rows = width, height
        self.offsets = [3*(y*width+(x if y & 1 else width-1-x))
                        for y in range(height) for x in range(width)]
        self.cells = []
        self.templates = []
        self.x_edges = self.y_edges = []
        self.raw = False
        self.frame = None
        self.last = [None] * len(self.offsets)
        self.origin = (0, 0)
        self.pitch = 1
        self.resize_job = None
        self.bind('<Configure>', self._resize)

    def _resize(self, event):
        # Coalesce the many Configure events generated by a window drag.
        if self.resize_job is None:
            self.resize_job = self.after(30, self.rebuild)

    def rebuild(self):
        if self.resize_job is not None:
            self.after_cancel(self.resize_job)
            self.resize_job = None
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 10:
            return
        self.delete('all')
        self.cells.clear()
        self.last = [None] * len(self.offsets)
        pitch = self.pitch = max(1, min((w-32)/self.cols, (h-32)/self.rows))
        x = round((w-pitch*self.cols)/2)
        y = round((h-pitch*self.rows)/2)
        self.origin = x, y
        right, bottom = w-x, h-y
        for pad, color, edge in ((12, '#1c2736', '#344257'), (9, '#0f1520', '#0b111a'),
                                 (6, '#070a10', '#242e3a')):
            rounded(self, x-pad, y-pad, right+pad, bottom+pad, pad+4, color, edge)
        self.x_edges = [round(i*pitch) for i in range(self.cols + 1)]
        self.y_edges = [round(i*pitch) for i in range(self.rows + 1)]
        width, height = self.x_edges[-1], self.y_edges[-1]
        self.image = tk.PhotoImage(master=self, width=width, height=height)
        self.create_image(x, y, image=self.image, anchor='nw')
        self.header = 'P6\n{} {}\n255\n'.format(width, height).encode('ascii')
        self.templates = []
        for i in range(len(self.offsets)):
            row, col = divmod(i, self.cols)
            w = self.x_edges[col+1] - self.x_edges[col]
            h = self.y_edges[row+1] - self.y_edges[row]
            self.templates.append(_template(w, h, self.raw))
            self.cells.append(None)
        if self.frame is not None:
            self.draw(self.frame)

    def at(self, x, y):
        col = bisect_right(self.x_edges, x-self.origin[0]) - 1
        row = bisect_right(self.y_edges, y-self.origin[1]) - 1
        if self.frame is not None and 0 <= col < self.cols and 0 <= row < self.rows:
            return col, row, self.pixel(self.frame, row*self.cols+col)
        return None

    def pixel(self, frame, index):
        k = self.offsets[index]
        return frame[k+1], frame[k], frame[k+2]

    def draw(self, frame):
        self.frame = frame
        changed = False
        for i, template in enumerate(self.templates):
            color = self.pixel(frame, i)
            if self.last[i] == color:
                continue
            self.last[i] = color
            table = bytes(color).ljust(256, b'\0') if self.raw else _led_table(color)
            self.cells[i] = tuple(line.translate(table) for line in template)
            changed = True
        if changed:
            # One binary image transfer per refresh instead of issuing up to
            # 768 separate canvas updates. PPM is built into Tk.
            parts = [self.header]
            for i in range(0, len(self.cells), self.cols):
                for line in zip(*self.cells[i:i+self.cols]):
                    parts.append(b''.join(line))
            self.tk.call(str(self.image), 'put', b''.join(parts), '-format', 'PPM')

    def export(self, filename, frame):
        photo = tk.PhotoImage(master=self, width=self.cols, height=self.rows)
        for y in range(self.rows):
            row = [rgb(self.pixel(frame, y*self.cols+x)) for x in range(self.cols)]
            photo.put('{'+' '.join(row)+'}', to=(0, y))
        photo.write(str(filename), format='png')
