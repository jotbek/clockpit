"""Preview the actual device UI and HTTP server using disposable firmware files.

Run: python tools/panel_preview.py
Uploaded Python is never executed on the computer. No hardware dependencies.
"""
import argparse
import ast
import importlib
from pathlib import Path
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.portal import FirmwareController, Manager
from core.display import MatrixDisplay
from core.live import LiveController
from core.webfiles import UpdateStore
from core.webhttp import now_ms


def preview_controller():
    tree = ast.parse((ROOT / 'clockpit.py').read_text(encoding='utf-8'))
    definition = next(node for node in tree.body if isinstance(node, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == 'modules' for t in node.targets))
    modules = [(ast.literal_eval(item.elts[0]), ast.literal_eval(item.elts[1]), 16, 16)
               for item in definition.value.elts]
    app = SimpleNamespace(modules=modules, selected_module=0, mode=0, intense=96)
    app.select_module = lambda value: setattr(app, 'selected_module', value)
    app.set_mode = lambda value, feedback=False: setattr(app, 'mode', value)
    app.set_brightness = lambda value, feedback=False: setattr(app, 'intense', value)
    return FirmwareController(app)


class PreviewRenderer:
    """Render only the built-in modules from this checkout, never uploaded files."""
    def __init__(self, manager):
        self.manager = manager
        self.app = manager.controller.app
        self.builtins = tuple(self.app.modules)
        pixels = SimpleNamespace(buf=bytearray(768), ORDER=(1, 0, 2), bpp=3, write=lambda: None)
        manager.controller = LiveController(manager, pixels)
        self.display = MatrixDisplay(manager.controller.feed, 16, 16)
        self.app.display = self.display
        self.clock = self.create(self.builtins[0])
        self.current = self.animation = None
        self.brightness = self.mode = None
        self.next_frame = 0

    def create(self, spec):
        name, cls, w, h = spec
        return getattr(importlib.import_module(name), cls)(w, h)

    def sample(self, animation):
        # Pico's RTC supplies UTC, including for the local-time sky.
        module = sys.modules[type(animation).__module__]
        if hasattr(module, 'time'):
            with patch.object(module, 'time', SimpleNamespace(localtime=time.gmtime)):
                return animation.get()
        return animation.get()

    def poll(self):
        app, display = self.app, self.display
        if self.manager.controller.play_clip():
            return
        spec = app.modules[app.selected_module]
        if spec not in self.builtins:
            self.current = self.animation = app.current_module = None
            display.pixels.count = 0
            return
        if self.brightness != app.intense:
            self.brightness = app.intense
            display.set_brightness(app.intense)
            self.next_frame = 0
            if self.manager.paused:
                display.pixels.write()
        if self.manager.paused:
            return
        if self.mode != app.mode:
            self.mode = app.mode
            self.next_frame = 0
        if spec != self.current:
            self.current = spec
            self.animation = app.current_module = self.create(spec)
            display.clear()
            self.next_frame = 0
        now = time.monotonic()
        if now < self.next_frame:
            return
        full, delay, changes = self.sample(self.animation)
        corners = app.mode == 2 and hasattr(self.animation, 'draw_corner_clock')
        if corners:
            self.animation.draw_corner_clock(time.gmtime())
        display.apply(full, changes, app.intense)
        if app.mode == 2 and not corners and spec != self.builtins[0]:
            display.show_overlay(self.sample(self.clock)[2], app.intense)
        else:
            display.pixels.write()
        self.next_frame = now + max(.04, delay)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='clockpit-panel-') as temporary:
        base = Path(temporary)
        for path in [ROOT / 'main.py', ROOT / 'clockpit.py',
                     *ROOT.glob('core/*.py'), *ROOT.glob('animations/*.py')]:
            dest = base / path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        store = UpdateStore(base.as_posix())
        manager = Manager('clockpit-preview', preview_controller(), store,
                          host='127.0.0.1', port=args.port,
                          index=str(ROOT / 'web/index.html'), preview=True)
        renderer = PreviewRenderer(manager)

        def restart():
            nonlocal renderer
            service = store.state().get('service')
            store.confirm()
            manager.controller = None if service else preview_controller()
            renderer = None if service else PreviewRenderer(manager)
            if manager.controller is not None:
                app = manager.controller.app
                app.web_labels = {}
                for item in store.modules():
                    app.web_labels[item['module']] = item['label']
                    if item['module'] not in [spec[0] for spec in app.modules]:
                        app.modules.insert(len(app.modules) - 1, (item['module'], item['class_name'], 16, 16))
            manager.paused = bool(service)
            manager.error = None
            manager.uptime = 0
            manager.last_tick = manager.started = manager.window_started = now_ms()

        manager.restart = restart
        print('Panel preview: http://127.0.0.1:%d' % manager.server.port, flush=True)
        print('Preview password: clockpit-preview', flush=True)
        print('Disposable files only. Uploaded Python is NOT executed. Ctrl+C to stop.', flush=True)
        try:
            while True:
                manager.poll()
                if renderer is not None:
                    renderer.poll()
                time.sleep(.002)
        except KeyboardInterrupt:
            pass
        finally:
            manager.close()


if __name__ == '__main__':
    main()
