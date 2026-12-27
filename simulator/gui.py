"""Clockpit desktop simulator. Run with python -m simulator.gui."""
from pathlib import Path
import random
import time
import tkinter as tk
from tkinter import filedialog, ttk

from core.localtime import local_seconds
from simulator.runtime import SimulatorRuntime, SPEED_OPTIONS
from simulator.widgets import (ACCENT, BG, CARD, EDGE, INK, MINT, MUTED, TEXT,
                               TILE, Button, Card, Matrix, Slider, font, led_colors, rgb)

PREVIEWS = Path(__file__).resolve().parents[1] / 'docs' / 'animations'
# Several scenes start completely dark or with a single dot.
POSTER_INDEX = {'FirePlasma': 10, 'MatrixRain': 18, 'Bounce': 22, 'Fireplace': 8,
                'DayCycle': 18, 'NetworkAddress': 15}
NAMES = {
    'Clock': ('Clock', 'Zegar'), 'FirePlasma': ('Fire plasma', 'Plazma'),
    'GameOfLife': ('Game of Life', 'Gra w życie'), 'Spiral': ('Spiral', 'Spirala'),
    'MatrixRain': ('Matrix rain', 'Matrix'), 'Bounce': ('Bounce', 'Odbicia'),
    'ColorVortex': ('Color vortex', 'Wir kolorów'), 'Lava': ('Lava', 'Lawa'),
    'Fireplace': ('Fireplace', 'Kominek'), 'Rainbow': ('Rainbow', 'Tęcza'),
    'Maze': ('Maze', 'Labirynt'), 'Santree': ('Santa tree', 'Choinka'),
    'DayCycle': ('Day cycle', 'Dzień i noc'), 'Pulsar': ('3D Pulsar', 'Pulsar 3D'),
    'Tunnel': ('3D Tunnel', 'Tunel 3D'), 'NetworkAddress': ('IP address', 'Adres IP'),
}
MODES = (('Animation', 'Animacja'), ('Brightness', 'Jasność'), ('With clock', 'Z zegarem'))


def label(parent, text='', size=13, color=TEXT, bold=False, **kw):
    return tk.Label(parent, text=text, bg=parent['bg'], fg=color, font=font(size, bold),
                    borderwidth=0, padx=0, pady=0, **kw)


def strip(parent):
    return tk.Frame(parent, bg=parent['bg'])


def thumbnails(parent, name):
    """Reuse the local README renders when available. They are never required."""
    path = PREVIEWS / (name + '.gif')
    try:
        if not path.is_file():
            return None
        # README GIFs retain the previous frame. Compose partial updates at
        # 16 × 16, sampling LED centers so grid lines never hide whole rows.
        photo = tk.PhotoImage(master=parent, width=16, height=16)
        for i in range(POSTER_INDEX.get(name, 0) + 1):
            gif = tk.PhotoImage(master=parent, file=str(path), format='gif -index {}'.format(i))
            photo.tk.call(str(photo), 'copy', str(gif), '-from', 5, 5, 160, 160, '-subsample', 10)
        for y in range(16):
            colors = [photo.get(x, y) for x in range(16)]
            row = [led_colors(*c)[1] if max(c) else '#0b111a' for c in colors]
            photo.put('{' + ' '.join(row) + '}', to=(0, y))
        return photo.zoom(3), photo.zoom(2), photo
    except (OSError, tk.TclError):
        return None


def entry(parent, variable, width):
    return tk.Entry(parent, textvariable=variable, width=width, font=font(13),
                    justify='center', bg=TILE, fg=INK, insertbackground=INK,
                    highlightthickness=1, highlightbackground=EDGE, highlightcolor=ACCENT,
                    selectbackground='#74432f', selectforeground=INK, relief='flat')


class SimulatorWindow:
    def __init__(self, root, runtime):
        self.root, self.runtime = root, runtime
        self.closed = self.focus_mode = self.failed = self.polish = False
        self.pending_selection = self.pending_brightness = None
        self.repeat_jobs = {}
        self.poll_job = self.level_job = self.help_window = None
        self.preview_frames = self.rate_start = 0
        self.fps = 0
        self.notice_until = 0
        self.pointer = self.hint = None
        self.module_names = [spec[1] for spec in runtime.app.modules]
        self.width, self.height = runtime.app.xres, runtime.app.yres
        self.status = tk.StringVar(root)
        self.level = tk.StringVar(root)
        self.search = tk.StringVar(root)
        self.translations = []
        self.pending_level = None
        self._previous = None
        self._style()
        root.title('Clockpit · Simulator')
        root.configure(bg=BG)
        root.geometry('{}x{}'.format(min(1160, max(800, root.winfo_screenwidth()-60)),
                                     min(760, max(540, root.winfo_screenheight()-96))))
        root.minsize(800, 540)
        root.resizable(True, True)
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.bind('<FocusOut>', self.cancel_repeats)
        root.bind('<KeyPress>', self.key)
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(1, weight=1)
        self._header()
        self.main = tk.Frame(root, bg=BG)
        self.main.grid(row=1, column=0, sticky='nsew', padx=16, pady=(13, 0))
        self.main.grid_propagate(False)
        self.main.grid_columnconfigure(0, weight=45, uniform='body')
        self.main.grid_columnconfigure(1, weight=55, uniform='body')
        self.main.grid_rowconfigure(0, weight=1)
        self.controls = tk.Frame(self.main, bg=BG)
        self.controls.grid(row=0, column=1, sticky='nsew', padx=(14, 0))
        # Parent sets both dimensions. The two canvases have no intrinsic size.
        self.controls.grid_propagate(False)
        self.controls.grid_columnconfigure(0, weight=1)
        self.controls.grid_rowconfigure(1, weight=1)
        self._preview()
        self._settings()
        self._gallery()
        self._footer()
        self._hints()
        self.main.bind('<Configure>', self._resize)
        self.localize()
        self.deadline = self.last_collection = time.monotonic()
        self.poll()

    def tr(self, english, polish):
        return polish if self.polish else english

    def _caption(self, parent, english, polish, *args, **kwargs):
        widget = label(parent, english, *args, **kwargs)
        self.translations.append((widget, english, polish))
        return widget

    def _style(self):
        style = ttk.Style(self.root)
        if 'clam' in style.theme_names():
            style.theme_use('clam')
        style.configure('Player.TCombobox', fieldbackground=CARD, background=CARD,
                        arrowcolor=MUTED, bordercolor=CARD, foreground=INK,
                        lightcolor=CARD, darkcolor=CARD, padding=4, arrowsize=13)
        style.map('Player.TCombobox', fieldbackground=[('readonly', CARD)],
                  selectbackground=[('readonly', CARD)], selectforeground=[('readonly', INK)],
                  bordercolor=[('focus', ACCENT)])
        for prop, value in (('background', TILE), ('foreground', INK), ('selectBackground', '#82442a'),
                            ('selectForeground', INK), ('font', font(14))):
            self.root.option_add('*TCombobox*Listbox.' + prop, value)

    def _header(self):
        bar = self.header = tk.Frame(self.root, bg='#101620')
        bar.grid(row=0, column=0, sticky='ew')
        inner = strip(bar)
        inner.pack(fill='x', padx=19, pady=10)
        logo = tk.Canvas(inner, width=32, height=32, bg=inner['bg'], highlightthickness=0)
        logo.pack(side='left', padx=(0, 9))
        pixels = tk.PhotoImage(master=self.root, width=32, height=32)
        for y, row in enumerate(('01110', '10001', '10100', '10001', '01110')):
            for x, lit in enumerate(row):
                if lit == '1':
                    left, top = 7*x, 7*y
                    color = INK if x == y == 2 else ACCENT
                    logo.create_rectangle(left, top, left+5, top+5, fill=color, outline='')
                    pixels.put(color, to=(left, top, left+5, top+5))
        self.root.iconphoto(False, pixels)
        label(inner, 'Clockpit', 23, INK, True).pack(side='left')
        label(inner, '/', 19, '#53627a').pack(side='left', padx=12)
        self._caption(inner, 'Simulator', 'Symulator', 16, MUTED).pack(side='left')
        self.language = Button(inner, 'PL', self.toggle_language, width=42)
        self.language.pack(side='right', padx=(8, 0))
        self.help_button = Button(inner, 'Shortcuts', self.shortcuts, width=86)
        self.help_button.pack(side='right')
        self.clock = label(inner, size=17, color=INK, bold=True, width=9)
        self.clock.pack(side='right', padx=(5, 13))
        self._caption(inner, 'Virtual time', 'Czas symulacji', 12, MUTED).pack(side='right')
        self.running = label(inner, size=13, color=MINT, bold=True)
        self.running.pack(side='right', padx=23)
        tk.Frame(bar, height=1, bg=EDGE).pack(fill='x')

    def _preview(self):
        card = self.preview_card = Card(self.main)
        card.grid(row=0, column=0, sticky='nsew')
        pane = card.body
        pane.grid_columnconfigure(0, weight=1)
        pane.grid_rowconfigure(1, weight=1)
        bar = self.preview_bar = strip(pane)
        bar.grid(row=0, column=0, sticky='ew', pady=(0, 10))
        self.matrix_heading = strip(bar)
        self.matrix_heading.pack(side='left')
        self._caption(self.matrix_heading, 'Matrix', 'Matryca', 17, INK, True).pack(side='left')
        label(self.matrix_heading, '{} × {}'.format(self.width, self.height), 12, MUTED).pack(side='left', padx=9)
        self.expand = Button(bar, icon='expand', command=self.toggle_focus)
        self.expand.pack(side='right')
        self.save = Button(bar, 'PNG', self.save_frame, width=52)
        self.save.pack(side='right', padx=6)
        self.raw = Button(bar, 'RGB', self.toggle_raw, width=50)
        self.raw.pack(side='right')
        self.canvas = Matrix(pane, self.width, self.height)
        self.canvas.grid(row=1, column=0, sticky='nsew')
        self.canvas.bind('<Motion>', self.inspect)
        self.canvas.bind('<Leave>', self.inspect)
        self.canvas.bind('<Double-Button-1>', lambda _e: self.toggle_focus())
        self.canvas.bind('<Button-1>', lambda _e: self.root.focus_set())
        player = strip(pane)
        player.grid(row=2, column=0, sticky='ew', pady=(12, 0))
        player.grid_columnconfigure(0, weight=1)
        self.module_combo = ttk.Combobox(player, state='readonly', style='Player.TCombobox',
                                         font=font(16, True), width=7, height=18, takefocus=True)
        self.module_combo.grid(row=0, column=0, sticky='ew', padx=(0, 6))
        self.module_combo.bind('<<ComboboxSelected>>', self.select_module)
        self.mode_text = label(player, size=12, color=MUTED, anchor='w')
        self.mode_text.grid(row=1, column=0, sticky='ew', padx=6)
        self.prev = Button(player, icon='prev', command=lambda: self.move(-1))
        self.play = Button(player, icon='pause', command=self.toggle_pause, primary=True, width=45, height=45)
        self.next = Button(player, icon='next', command=lambda: self.move(1))
        self.step = Button(player, icon='step', command=self.step_frame)
        for col, button in enumerate((self.prev, self.play, self.next, self.step), 1):
            button.grid(row=0, column=col, rowspan=2, padx=(4, 0))

    def _settings(self):
        card = self.settings = Card(self.controls, pad=12)
        card.grid(row=0, column=0, sticky='nsew', pady=(0, 12))
        panel = card.body
        panel.grid_columnconfigure(1, weight=1)
        for i, words in enumerate((('Brightness', 'Jasność'), ('Speed', 'Tempo'), ('Mode', 'Tryb'))):
            panel.grid_rowconfigure(i, weight=1, uniform='sliders')
            self._caption(panel, *words, 13, TEXT, True).grid(row=i, column=0, sticky='w', padx=(3, 10))
        row = strip(panel)
        row.grid(row=0, column=1, sticky='ew')
        self.brightness = Slider(row, 255, self.adjust_level)
        self.brightness.pack(side='left', fill='x', expand=True)
        self.level_entry = entry(row, self.level, 4)
        self.level_entry.pack(side='right', ipady=5, padx=(5, 1))
        self.level_entry.bind('<Return>', self.commit_level)
        self.level_entry.bind('<Escape>', self.cancel_level)
        self.level_entry.bind('<FocusOut>', self.commit_level)
        self.level_entry.bind('<FocusIn>', lambda _e: self.level_entry.selection_range(0, 'end'))
        self.percent = label(row, size=14, color=ACCENT, bold=True, width=5, anchor='e')
        self.percent.pack(side='right')
        row = strip(panel)
        row.grid(row=1, column=1, sticky='ew')
        self.speed_down = Button(row, '−', lambda: self.change_speed(-1), width=32, height=30, size=17)
        self.speed_up = Button(row, '+', lambda: self.change_speed(1), width=32, height=30, size=17)
        self.speed_scale = Slider(row, len(SPEED_OPTIONS)-1, self.set_speed_at, '#a995ff')
        self.speed_reset = Button(row, '1×', lambda: self.set_speed_at(SPEED_OPTIONS.index(1.0)),
                                  width=66, height=30)
        self.speed_down.pack(side='left')
        self.speed_scale.pack(side='left', fill='x', expand=True, padx=4)
        self.speed_up.pack(side='left')
        self.speed_reset.pack(side='right', padx=(8, 0))
        modes = strip(panel)
        modes.grid(row=2, column=1, sticky='ew')
        self.modes = []
        for i in range(len(MODES)):
            modes.grid_columnconfigure(i, weight=1, uniform='modes')
            b = Button(modes, command=lambda i=i: self.submit('mode', i), height=32, size=12)
            b.grid(row=0, column=i, padx=(0 if not i else 5, 0), sticky='ew')
            self.modes.append(b)

    def _gallery(self):
        card = self.gallery = Card(self.controls, pad=12)
        card.grid(row=1, column=0, sticky='nsew')
        card.body.grid_columnconfigure(0, weight=1)
        card.body.grid_rowconfigure(1, weight=1)
        bar = strip(card.body)
        bar.grid(row=0, column=0, sticky='ew', pady=(0, 7))
        self._caption(bar, 'Animations', 'Animacje', 16, INK, True).pack(side='left', padx=(2, 0))
        self.count = label(bar, size=12, color=MUTED, bold=True)
        self.count.pack(side='left', padx=7)
        self.shuffle = Button(bar, 'Shuffle', self.random_module, width=74, height=31, size=12)
        self.shuffle.pack(side='right')
        self.effect = Button(bar, command=self.trigger, width=96, height=31, size=12)
        self.effect.update_view(active=True)
        self.search_box = entry(bar, self.search, 12)
        self.search_box.pack(side='right', ipady=5, padx=(0, 7))
        self.search_box.bind('<FocusIn>', self.begin_search)
        self.search_box.bind('<FocusOut>', self.end_search)
        self.search_box.bind('<Escape>', self.clear_search)
        self.search_box.bind('<Return>', self.search_enter)
        self.search.trace_add('write', self.filter_modules)
        self.grid = strip(card.body)
        self.grid.grid(row=1, column=0, sticky='nsew')
        self.tiles = []
        self.matches = []
        for i, name in enumerate(self.module_names):
            b = Button(self.grid, text=name, photos=thumbnails(self.root, name),
                       command=lambda i=i: self.pick(i), width=1, height=1)
            self.tiles.append(b)
        for col in range(3):
            self.grid.grid_columnconfigure(col, weight=1, uniform='tile')
        for row in range((len(self.tiles)+2)//3):
            self.grid.grid_rowconfigure(row, weight=1, uniform='tile')
        self.no_match = label(self.grid, size=14, color=MUTED)

    def _footer(self):
        bar = tk.Frame(self.root, bg=BG)
        bar.grid(row=2, column=0, sticky='ew', padx=18, pady=9)
        self.buttons = {}
        for action, text in (('plus', '+'), ('mode', 'Mode'), ('minus', '−')):
            b = Button(bar, text, lambda a=action: self.submit('button', a),
                       width=66 if action == 'mode' else 41, height=31,
                       size=13 if action == 'mode' else 17,
                       hold=lambda a=action: self.press(a), release=lambda a=action: self.release(a))
            b.pack(side='right', padx=(5, 0))
            self.buttons[action] = b
        self._caption(bar, 'Case buttons', 'Przyciski obudowy', 12, MUTED).pack(side='right', padx=8)
        self.rate = label(bar, size=13, color=MINT, bold=True, width=9)
        self.rate.pack(side='left')
        tk.Frame(bar, width=1, height=18, bg=EDGE).pack(side='left', padx=12)
        self.info = label(bar, color=MUTED, textvariable=self.status, anchor='w', width=1)
        self.info.pack(side='left', fill='x', expand=True)

    def _resize(self, event):
        self.controls.grid_rowconfigure(0, minsize=max(142, min(190, event.height//4+12)))

    def _hints(self):
        # Use the status bar so hints never cover the matrix or take focus.
        for widget, en, pl in (
                (self.expand, 'F  ·  Toggle focus view', 'F  ·  Zmień rozmiar podglądu'),
                (self.save, 'Ctrl S  ·  Save a 16 × 16 PNG', 'Ctrl S  ·  Zapisz PNG 16 × 16'),
                (self.raw, 'R  ·  Switch between LEDs and raw RGB', 'R  ·  Przełącz diody i surowe RGB'),
                (self.prev, '←  ·  Previous animation', '←  ·  Poprzednia animacja'),
                (self.next, '→  ·  Next animation', '→  ·  Następna animacja'),
                (self.play, 'Space  ·  Pause or resume', 'Spacja  ·  Pauza lub wznowienie'),
                (self.step, '.  ·  Step once while paused', '.  ·  Jedna klatka w pauzie'),
                (self.speed_reset, '0  ·  Reset speed to 1×', '0  ·  Przywróć tempo 1×'),
                (self.level_entry, 'Brightness from 0 to 255', 'Jasność od 0 do 255'),
                (self.search_box, 'Ctrl F  ·  Search in English or Polish', 'Ctrl F  ·  Szukaj po polsku lub angielsku'),
                (self.effect, 'B  ·  Boost or open a portal', 'B  ·  Dopalacz lub otwarcie portalu')):
            widget.bind('<Enter>', lambda _e, words=(en, pl): self._hint(words), add='+')
            widget.bind('<Leave>', lambda _e: self._hint(None), add='+')

    def _hint(self, words):
        self.hint = words

    def localize(self):
        for widget, english, polish in self.translations:
            widget.configure(text=self.tr(english, polish))
        self.language.update_view(text=self.tr('PL', 'EN'))
        self.help_button.update_view(text=self.tr('Shortcuts', 'Skróty'))
        self.shuffle.update_view(text=self.tr('Shuffle', 'Losuj'))
        self.no_match.configure(text=self.tr('No matching animations', 'Brak pasujących animacji'))
        for i, pair in enumerate(MODES):
            self.modes[i].update_view(text=self.tr(*pair))
        self.names = [self.tr(*NAMES.get(n, (n, n))) for n in self.module_names]
        for name, tile in zip(self.names, self.tiles):
            tile.update_view(text=name)
        self.module_combo.configure(values=self.names)
        self.module_combo.current(self.runtime.snapshot()['module'])
        self.clear_search()
        self._previous = None

    def toggle_language(self):
        self.polish = not self.polish
        self.localize()

    def begin_search(self, _event=None):
        if self.search.get() == self.placeholder:
            self.search.set('')
        self.search_box.configure(fg=INK)

    def end_search(self, _event=None):
        if not self.search.get():
            self.search_box.configure(fg=MUTED)
            self.search.set(self.placeholder)

    def clear_search(self, _event=None):
        self.placeholder = self.tr('Search…', 'Szukaj…')
        self.search.set('')
        self.root.focus_set()
        self.end_search()
        return 'break'

    def filter_modules(self, *_):
        term = self.search.get().strip().casefold()
        if term == self.placeholder.casefold():
            term = ''
        self.matches = []
        for i, (name, b) in enumerate(zip(self.module_names, self.tiles)):
            if term in (' '.join(NAMES.get(name, ())) + ' ' + name).casefold():
                row, col = divmod(len(self.matches), 3)
                b.grid(row=row, column=col, sticky='nsew', padx=(3 if col else 0, 0 if col == 2 else 3),
                       pady=(5 if row else 0, 0))
                self.matches.append(i)
            else:
                b.grid_remove()
        self.count.configure(text=str(len(self.matches)))
        if self.matches:
            self.no_match.place_forget()
        else:
            self.no_match.place(relx=.5, rely=.5, anchor='center')

    def search_enter(self, _event=None):
        if self.matches:
            self.pick(self.matches[0])
        return 'break'

    def notice(self, message):
        if self.failed:
            return
        self.notice_until = time.monotonic() + 3
        self.status.set(message)

    def submit(self, command, value):
        try:
            return self.runtime.post(command, value)
        except (ValueError, RuntimeError) as error:
            self.notice(str(error))
            return None

    def press(self, action):
        if action in self.repeat_jobs:
            return 'break'
        self.submit('button', action)
        if action != 'mode':
            self.repeat_jobs[action] = self.root.after(350, self.repeat, action)
        return 'break'

    def repeat(self, action):
        if action in self.repeat_jobs and not self.closed:
            self.submit('button', action)
            self.repeat_jobs[action] = self.root.after(120, self.repeat, action)

    def release(self, action):
        job = self.repeat_jobs.pop(action, None)
        if job is not None:
            self.root.after_cancel(job)
        return 'break'

    def cancel_repeats(self, event=None):
        for action in tuple(self.repeat_jobs):
            self.release(action)

    def select_module(self, event=None):
        self.pick(self.module_combo.current())

    def pick(self, index):
        if 0 <= index < len(self.module_names) and not self.failed:
            self.clear_search()
            self.module_combo.current(index)
            self.pending_selection = self.submit('module', index)

    def move(self, offset):
        self.pick(self.module_combo.current()+offset)

    def random_module(self):
        current = self.module_combo.current()
        pool = [i for i, name in enumerate(self.module_names) if i != current and name != 'NetworkAddress']
        if pool:
            self.pick(random.choice(pool))

    def toggle_pause(self):
        self.runtime.set_paused(not self.runtime.snapshot()['paused'])

    def step_frame(self):
        if self.runtime.snapshot()['paused']:
            self.submit('step', None)

    def trigger(self):
        s = self.runtime.snapshot()
        if s['effect'] in ('boost', 'portal') and not s['paused'] and s['brightness']:
            self.submit('effect', s['effect'])

    def toggle_focus(self):
        self.focus_mode = not self.focus_mode
        self.pointer = self.hint = None
        self.expand.update_view(icon='shrink' if self.focus_mode else 'expand', active=self.focus_mode)
        if self.focus_mode:
            self.header.grid_remove()
            self.controls.grid_remove()
            self.main.grid_configure(padx=6, pady=(5, 0))
            self.matrix_heading.pack_forget()
            self.preview_bar.grid_configure(row=2, column=1, padx=(12, 0), pady=(12, 0))
        else:
            self.header.grid()
            self.controls.grid()
            self.main.grid_configure(padx=16, pady=(13, 0))
            self.matrix_heading.pack(side='left')
            self.preview_bar.grid_configure(row=0, column=0, padx=0, pady=(0, 10))
        span = 2 if self.focus_mode else 1
        self.preview_card.grid_configure(columnspan=span)
        self.canvas.grid_configure(columnspan=span)
        self.root.focus_set()

    def toggle_raw(self):
        self.canvas.raw = not self.canvas.raw
        self.raw.update_view(active=self.canvas.raw)
        self.canvas.rebuild()
        self.notice(self.tr('Raw RGB · exact LED bytes', 'RGB · dokładne wartości diod') if self.canvas.raw
                    else self.tr('LED preview', 'Podgląd diod'))

    def inspect(self, event):
        self.pointer = None if event.type == tk.EventType.Leave else (event.x, event.y)

    def save_frame(self):
        # Pin the frame before the native dialog starts its nested event loop.
        frame = self.canvas.frame
        if not frame:
            return
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension='.png',
                                            filetypes=[('PNG', '*.png')],
                                            initialfile='Clockpit-{}.png'.format(
                                                self.module_names[self.runtime.snapshot()['module']]))
        if path:
            try:
                self.canvas.export(path, frame)
                self.notice(self.tr('Saved ', 'Zapisano ') + Path(path).name)
            except (OSError, tk.TclError) as error:
                self.notice(str(error))

    def change_speed(self, direction):
        self.runtime.step_speed(direction)
        self.refresh_speed()

    def set_speed_at(self, index):
        self.runtime.set_speed(SPEED_OPTIONS[index])
        self.refresh_speed()

    def refresh_speed(self, speed=None):
        if speed is None:
            speed = self.runtime.snapshot()['speed']
        value = '{:g}×'.format(speed)
        self.speed_reset.update_view(text=value, active=speed != 1)
        self.speed_scale.set(SPEED_OPTIONS.index(speed))
        self.speed_down.update_view(enabled=speed > SPEED_OPTIONS[0])
        self.speed_up.update_view(enabled=speed < SPEED_OPTIONS[-1])

    def display_level(self, value):
        self.brightness.set(value)
        self.percent.configure(text='{}%'.format(round(value*100/255)))
        if self.level.get() != str(value):
            self.level.set(str(value))

    def adjust_level(self, value):
        self.pending_level = value
        self.display_level(value)
        # Coalesce pointer events without growing the worker command queue.
        if self.level_job is None:
            self.level_job = self.root.after(22, self.flush_level)

    def flush_level(self):
        self.level_job = None
        self.pending_brightness = self.submit('brightness', self.pending_level)
        self.pending_level = None

    def commit_level(self, event=None):
        if self.closed or self.failed:
            return 'break'
        value = self.level.get().strip()
        if value.isascii() and value.isdigit() and len(value) <= 3 and int(value) <= 255:
            if int(value) != self.brightness.value:
                self.adjust_level(int(value))
        else:
            self.notice(self.tr('Enter a brightness from 0 to 255.', 'Podaj jasność od 0 do 255.'))
        self.level.set(str(self.brightness.value))
        if event is None or event.type != tk.EventType.FocusOut:
            self.root.focus_set()
        return 'break'

    def cancel_level(self, _event=None):
        self.level.set(str(self.brightness.value))
        self.root.focus_set()
        return 'break'

    def key(self, event):
        key = event.keysym.lower()
        if event.state & 4 and key == 's':
            self.save_frame()
            return 'break'
        if self.failed:
            return
        if (event.state & 4 and key == 'f') or key == 'slash':
            if self.focus_mode:
                self.toggle_focus()
            self.search_box.focus_set()
            self.search_box.selection_range(0, 'end')
            return 'break'
        if isinstance(event.widget, (tk.Entry, ttk.Combobox)):
            return
        if event.state & 4:
            return
        if key == 'escape':
            if self.focus_mode:
                self.toggle_focus()
            else:
                self.clear_search()
            return 'break'
        actions = {
            'space': self.toggle_pause, 'period': self.step_frame,
            'left': lambda: self.move(-1), 'right': lambda: self.move(1),
            'up': self.buttons['plus'].invoke, 'down': self.buttons['minus'].invoke,
            'm': self.buttons['mode'].invoke, 'f': self.toggle_focus,
            'bracketleft': lambda: self.change_speed(-1), 'bracketright': lambda: self.change_speed(1),
            '0': self.speed_reset.invoke, 'r': self.toggle_raw, 'b': self.trigger,
            'f1': self.shortcuts, 'question': self.shortcuts,
        }
        if key in actions:
            actions[key]()
            return 'break'

    def shortcuts(self):
        if self.help_window is not None and self.help_window.winfo_exists():
            self.help_window.lift()
            return
        window = self.help_window = tk.Toplevel(self.root)
        window.title(self.tr('Keyboard shortcuts', 'Skróty klawiaturowe'))
        window.transient(self.root)
        window.configure(bg=CARD)
        window.resizable(False, False)
        panel = strip(window)
        panel.pack(padx=22, pady=17)
        rows = [
            ('Space', 'Pause or resume', 'Pauza lub wznowienie'),
            ('.', 'Step once while paused', 'Jedna klatka w pauzie'),
            ('←  →', 'Previous or next animation', 'Poprzednia lub następna animacja'),
            ('↑  ↓  M', 'Case buttons +, −, Mode', 'Przyciski +, −, Mode'),
            ('[  ]  0', 'Slower, faster, reset speed', 'Wolniej, szybciej, normalne tempo'),
            ('Ctrl F', 'Find an animation', 'Wyszukaj animację'),
            ('F', 'Toggle focus view', 'Powiększ lub zmniejsz podgląd'),
            ('R', 'Toggle raw RGB values', 'Przełącz surowe kolory RGB'),
            ('B', 'Boost or open portal', 'Dopalacz lub portal'),
            ('Ctrl S', 'Save the 16 × 16 PNG', 'Zapisz PNG 16 × 16'),
            ('Esc', 'Close this window or exit focus', 'Zamknij pomoc lub wróć z powiększenia'),
        ]
        for i, (keys, en, pl) in enumerate(rows):
            label(panel, keys, 13, ACCENT, True).grid(row=i, column=0, sticky='w', pady=5, padx=(0, 20))
            label(panel, self.tr(en, pl), 14).grid(row=i, column=1, sticky='w')
        window.bind('<Escape>', lambda _e: window.destroy())
        window.focus_set()

    def playback(self, s):
        index, paused = s['module'], s['paused']
        self.running.configure(text=self.tr('●  Paused', '●  Pauza') if paused else self.tr('●  Running', '●  Działa'),
                               fg=ACCENT if paused else MINT)
        self.play.update_view(icon='play' if paused else 'pause')
        self.step.update_view(enabled=paused)
        self.prev.update_view(enabled=index > 0)
        self.next.update_view(enabled=index + 1 < len(self.tiles))
        for i, tile in enumerate(self.tiles):
            tile.update_view(active=i == index)
        for i, mode in enumerate(self.modes):
            mode.update_view(active=i == s['mode'])
        self.mode_text.configure(text=self.tr(*MODES[s['mode']]))
        effect = s['effect']
        if effect:
            if not self.effect.winfo_manager():
                self.effect.pack(side='right', padx=(0, 7), before=self.search_box)
            if effect in ('boost', 'boosting'):
                text = self.tr('Boost', 'Dopalacz') if effect == 'boost' else self.tr('Boosting', 'Przyspiesza')
            else:
                text = self.tr('Open portal', 'Otwórz portal') if effect == 'portal' else self.tr('In portal', 'Przelot')
            self.effect.update_view(text=text, enabled=bool(not paused and s['brightness']
                                                            and effect in ('boost', 'portal')))
        else:
            self.effect.pack_forget()

    def report_failure(self, s):
        self.failed = True
        self.cancel_repeats()
        self.status.set(self.tr('Worker stopped', 'Błąd symulacji') + ' · ' + s['error']
                        if s['error'] else self.tr('Simulator stopped', 'Symulator zatrzymany'))
        self.info.configure(fg='#ff938a')
        self.running.configure(text=self.tr('●  Stopped', '●  Zatrzymano'), fg='#ff938a')
        for widget in [*self.buttons.values(), *self.modes, *self.tiles, self.play, self.step,
                       self.prev, self.next, self.effect, self.shuffle, self.speed_reset,
                       self.speed_down, self.speed_up]:
            widget.update_view(enabled=False)
        for widget in (self.module_combo, self.brightness, self.speed_scale, self.level_entry, self.search_box):
            widget.configure(state='disabled')

    def describe(self, s, now):
        if now < self.notice_until:
            return
        point = self.canvas.at(*self.pointer) if self.pointer else None
        if self.hint:
            text = self.tr(*self.hint)
        elif point:
            x, y, color = point
            text = 'X {:02}   Y {:02}     RGB {}   {}'.format(x, y, color, rgb(color).upper())
        else:
            text = '{}   ·   {}   ·   {} / 255'.format(self.names[s['module']],
                                                       self.tr(*MODES[s['mode']]), s['brightness'])
        if self.status.get() != text:
            self.status.set(text)

    def poll(self):
        if self.closed:
            return
        now = time.monotonic()
        if now - self.last_collection >= 1:
            self.runtime.collect_garbage()
            self.fps = (self.preview_frames-self.rate_start)/(now-self.last_collection)
            self.rate_start, self.last_collection = self.preview_frames, now
            self.rate.configure(text='{:.0f} FPS'.format(self.fps))
        frame = self.runtime.take_frame()
        if frame is not None:
            self.canvas.draw(frame)
            self.preview_frames += 1
        s = self.runtime.snapshot()
        if s['error'] or s['stopped']:
            self.report_failure(s)
            return
        if self.pending_selection is not None and s['acknowledged'] >= self.pending_selection:
            self.pending_selection = None
        if self.pending_selection is None and self.module_combo.current() != s['module']:
            self.module_combo.current(s['module'])
        if self.pending_brightness is not None and s['acknowledged'] >= self.pending_brightness:
            self.pending_brightness = None
        if (self.pending_brightness is None and self.pending_level is None
                and str(self.root.tk.call('focus')) != str(self.level_entry)
                and self.level.get() != str(s['brightness'])):
            self.display_level(s['brightness'])
        current = (s['module'], s['mode'], s['speed'], s['paused'], s['brightness'], s['effect'])
        if self._previous != current:
            self.playback(s)
            self.refresh_speed(s['speed'])
            self._previous = current
        seconds = local_seconds(time.gmtime(s['utc']))
        stamp = '{:02}:{:02}:{:02}'.format(seconds//3600, seconds//60 % 60, seconds % 60)
        if self.clock['text'] != stamp:
            self.clock.configure(text=stamp)
        self.describe(s, now)
        # Compensate for rendering time and timer granularity. Drop missed
        # deadlines after a modal dialog instead of replaying old frames.
        end = time.monotonic()
        self.deadline = max(end, self.deadline + 1/30)
        self.poll_job = self.root.after(max(1, round(1000 * (self.deadline-end))), self.poll)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.cancel_repeats()
        for job in (self.poll_job, self.level_job, self.canvas.resize_job):
            if job is not None:
                self.root.after_cancel(job)
        self.runtime.stop()
        self.root.destroy()


def run():
    runtime = SimulatorRuntime().start()
    root = None
    try:
        root = tk.Tk()
        window = SimulatorWindow(root, runtime)
        print('[simulator] ready: 16x16, {} modules'.format(len(window.module_names)), flush=True)
        root.mainloop()
    finally:
        runtime.stop()
        if root is not None:
            try:
                if root.winfo_exists():
                    root.destroy()
            except tk.TclError:
                pass


if __name__ == '__main__':
    run()
