"""Preview the actual device UI and HTTP server using disposable firmware files.

Run: python tools/panel_preview.py
Uploaded Python is never executed on the computer. No hardware dependencies.
"""
import argparse
import ast
from pathlib import Path
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.portal import FirmwareController, Manager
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

        def restart():
            service = store.state().get('service')
            store.confirm()
            manager.controller = None if service else preview_controller()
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
                time.sleep(.002)
        except KeyboardInterrupt:
            pass
        finally:
            manager.close()


if __name__ == '__main__':
    main()
