"""Protected launcher, recovery mode and cooperative Clockpit web controls."""
import sys
import os
import time
import gc
from core.webfiles import UpdateStore, exists
from core.webhttp import HTTPServer, now_ms, diff_ms


def settings():
    import secrets
    key = getattr(secrets, 'web_password', '')
    if not getattr(secrets, 'web_enabled', True) or not key:
        return None
    minimum = 8 if getattr(secrets, 'web_allow_short_password', False) is True else 12
    if not isinstance(key, str) or not minimum <= len(key) <= 128 or any(
            ord(c) < 33 or ord(c) > 126 for c in key):
        raise ValueError('web_password must contain %d-128 ASCII characters without spaces in secrets.py.' % minimum)
    proxy_token = getattr(secrets, 'web_proxy_token', '')
    if proxy_token != '' and (not isinstance(proxy_token, str) or not 32 <= len(proxy_token) <= 128 or
                              any(not ('a' <= c <= 'z' or 'A' <= c <= 'Z' or '0' <= c <= '9' or
                                       c in '_-') for c in proxy_token)):
        raise ValueError('web_proxy_token must be a URL-safe token of 32-128 characters.')
    port = getattr(secrets, 'web_port', 80)
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('web_port must be an integer from 1 to 65535.')
    return {'password': key, 'proxy_token': proxy_token, 'port': port, 'ssid': secrets.wifi_name,
            'wifi_password': secrets.wifi_pass}


def enabled():
    return settings() is not None


def restart_device():
    import machine
    machine.reset()


def memory_free():
    return gc.mem_free() if hasattr(gc, 'mem_free') else None


class FirmwareController:
    def __init__(self, app):
        self.app = app

    def status(self):
        app = self.app
        return {'module': app.selected_module, 'mode': app.mode,
                'brightness': app.intense,
                'modules': [{'id': i, 'name': getattr(app, 'web_labels', {}).get(
                    spec[0], 'Network address' if spec[1] == 'NetworkAddress' else spec[1])}
                            for i, spec in enumerate(app.modules)]}

    def control(self, data):
        app = self.app
        allowed = ('module', 'mode', 'brightness')
        if not data or any(k not in allowed for k in data):
            raise ValueError('Invalid control command.')
        for key, value in data.items():
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError('The value must be an integer.')
            limit = len(app.modules) - 1 if key == 'module' else (2 if key == 'mode' else 255)
            if not 0 <= value <= limit:
                raise ValueError('Value out of range.')
        if 'module' in data and data['module'] != app.selected_module:
            app.select_module(data['module'])
        if 'mode' in data:
            app.set_mode(data['mode'], feedback=False)
        if 'brightness' in data:
            app.set_brightness(data['brightness'], feedback=False)


class Manager:
    def __init__(self, password, controller=None, store=None, host='0.0.0.0', port=80,
                 index='web/index.html', restart=None, preview=False, error=None):
        self.store = store or UpdateStore()
        self.controller, self.preview, self.error = controller, preview, error
        self.paused = controller is None
        self.restart = restart or restart_device
        self.restart_requested_at = None
        self.started = self.last_tick = self.last_poll = now_ms()
        self.uptime = self.frames = self.render_total = self.render_samples = 0
        self.window_started = self.started
        self.fps = self.render_ms = None
        state = self.store.state()
        self.confirmed = not bool(state['pending'] or state.get('registry_pending'))
        self.successful_frames = 0
        self.network = self.network_config = None
        self.last_network_check = self.started
        self.ip = '127.0.0.1' if preview else None
        self.server = HTTPServer(self, password, host, port, index)

    def status(self):
        state = self.store.state()
        info = {'service': self.controller is None, 'preview': self.preview,
                'paused': self.paused, 'uploading': self.server.uploading,
                'pending': state['pending'],
                'restart_required': bool(state['pending'] or state.get('registry_pending')),
                'free_bytes': memory_free(), 'uptime_seconds': self.uptime // 1000,
                'fps': self.fps, 'render_ms': self.render_ms, 'ip': self.ip,
                'error': self.error, 'max_upload_bytes': 32768,
                'module': None, 'mode': 0, 'brightness': 0, 'modules': []}
        if self.controller is not None:
            info.update(self.controller.status())
        if not self.preview:
            import machine
            info['cpu_mhz'] = machine.freq() // 1000000
        else:
            info['cpu_mhz'] = None
        return info

    def pause_for_update(self):
        self.paused = True

    def request(self, method, path, data, query):
        if method == 'GET' and path == '/api/status':
            return self.status()
        if method == 'GET' and path == '/api/files':
            return {'files': self.store.files()}
        if method != 'POST':
            return None
        if not isinstance(data, dict):
            raise ValueError('A JSON object is required.')
        if path == '/api/control':
            if self.controller is None:
                raise ValueError('Animations are disabled in service mode.')
            if self.status()['restart_required']:
                raise ValueError('Restart Clockpit after updating files.')
            self.controller.control(data)
            return {'ok': True}
        if path == '/api/pause':
            value = data.get('paused')
            if not isinstance(value, bool):
                raise ValueError('Invalid pause value.')
            if not value and (self.controller is None or self.status()['restart_required']):
                raise ValueError('Restart Clockpit after updating files.')
            self.paused = value
            return {'ok': True}
        if path == '/api/restore':
            self.pause_for_update()
            self.store.restore(data.get('path', ''))
            return {'ok': True, 'restart_required': True}
        if path == '/api/register':
            self.store.register(data.get('path', ''), data.get('class_name', ''), data.get('label', ''))
            self.pause_for_update()
            return {'ok': True, 'restart_required': True}
        if path == '/api/restart':
            mode = data.get('mode', 'normal')
            if mode not in ('normal', 'service'):
                raise ValueError('Invalid restart mode.')
            self.store.service(mode == 'service')
            self.restart_requested_at = now_ms()
            return {'ok': True, 'restarting': True}
        return None

    def frame_done(self, render_us=None):
        self.frames += 1
        self.successful_frames += 1
        if render_us is not None:
            self.render_total += render_us
            self.render_samples += 1
        elapsed = diff_ms(now_ms(), self.window_started)
        if elapsed >= 2000:
            self.fps = round(self.frames * 1000 / elapsed, 1)
            self.render_ms = round(self.render_total / self.render_samples / 1000, 2) if self.render_samples else None
            self.frames = self.render_total = self.render_samples = 0
            self.window_started = now_ms()
        if not self.confirmed and self.successful_frames >= 5 and self.uptime >= 5000:
            self.store.confirm()
            self.confirmed = True

    def poll(self):
        now = now_ms()
        elapsed = diff_ms(now, self.last_tick)
        if elapsed >= 0:
            self.uptime += elapsed
        self.last_tick = now
        if diff_ms(now, self.last_poll) >= 2:
            self.last_poll = now
            self.server.poll()
        if self.restart_requested_at is not None and diff_ms(now, self.restart_requested_at) >= 750 and self.server.client is None:
            self.restart_requested_at = None
            self.restart()
        if self.network is not None and diff_ms(now, self.last_network_check) >= 30000:
            self.last_network_check = now
            try:
                if self.network.isconnected():
                    current = self.network.ifconfig()[0]
                    if current != self.ip:
                        self.ip = current
                        print('Clockpit panel: http://%s:%d' % (current, self.server.port))
                else:
                    self.ip = None
                    self.network.active(True)
                    self.network.connect(self.network_config['ssid'], self.network_config['wifi_password'])
            except OSError:
                pass

    def sleep(self, seconds, watchdog=None):
        start = now_ms()
        duration = max(0, int(seconds * 1000))
        self.poll()
        while diff_ms(now_ms(), start) < duration:
            if watchdog is not None:
                watchdog.feed()
            time.sleep(min(.005, max(0, duration - diff_ms(now_ms(), start)) / 1000))
            self.poll()

    def close(self):
        self.server.close()


def _network(config, connect=False, watchdog=None):
    import network
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if connect and not wlan.isconnected():
        wlan.connect(config['ssid'], config['wifi_password'])
        start = now_ms()
        while not wlan.isconnected() and diff_ms(now_ms(), start) < 20000:
            if watchdog is not None:
                watchdog.feed()
            if wlan.status() < 0:
                break
            time.sleep(.1)
    return wlan


def _manager(config, store, app=None, error=None, watchdog=None):
    controller = FirmwareController(app) if app is not None else None
    manager = Manager(config['password'], controller, store, port=config['port'], error=error)
    manager.server.proxy_token = config.get('proxy_token', '')
    manager.network_config = config
    try:
        manager.network = _network(config, connect=app is None, watchdog=watchdog)
    except Exception:
        manager.close()
        raise
    if manager.network.isconnected():
        manager.ip = manager.network.ifconfig()[0]
        print('Clockpit panel: http://%s:%d' % (manager.ip, manager.server.port))
    else:
        print('Waiting for Wi-Fi. Check the network and credentials in secrets.py.')
    return manager


def serve(config, store, error=None, watchdog=None):
    manager = _manager(config, store, error=error, watchdog=watchdog)
    print('Clockpit: service mode. Restore application files using the web panel.')
    last_gc = now_ms()
    try:
        while True:
            if watchdog is not None:
                watchdog.feed()
            manager.poll()
            time.sleep(.005)
            if diff_ms(now_ms(), last_gc) >= 30000:
                gc.collect()
                last_gc = now_ms()
    finally:
        manager.close()


def launch():
    config = settings()
    store = UpdateStore()
    state = store.recover()
    import machine
    held = machine.Pin(5, machine.Pin.IN, machine.Pin.PULL_UP).value() == 0
    if config is not None and (held or state.get('service') or state.get('trial')):
        return serve(config, store, 'The previous update did not confirm a successful startup.' if state.get('trial') else None)
    manager = app = None
    failure = None
    try:
        store.trial()
        app = __import__('clockpit')
        # Extra files are registered explicitly; uploading never executes code.
        existing = [spec[0] for spec in app.modules]
        app.web_labels = {}
        for item in store.modules():
            app.web_labels[item['module']] = item.get('label', item['class_name'])
            if item['module'] not in existing:
                # Keep the address display last, including after custom registrations.
                index = len(app.modules) - 1 if app.modules[-1][1] == 'NetworkAddress' else len(app.modules)
                app.modules.insert(index, (item['module'], item['class_name'], app.xres, app.yres))
        if config is not None:
            manager = _manager(config, store, app)
            app.web_manager = manager
        app.run()
    except Exception as error:
        failure = str(error)[:240] or type(error).__name__
        print('Clockpit stopped:', failure)
        try:
            with open('clockpit-crash.log', 'w') as dest:
                if app is not None:
                    dest.write('module=%s stage=%s\n' % (
                        getattr(app, 'selected_module', '?'), getattr(app, 'run_stage', '?')))
                if hasattr(sys, 'print_exception'):
                    sys.print_exception(error, dest)
                else:
                    dest.write(failure)
        except OSError:
            pass
        if config is None:
            raise
    finally:
        if manager is not None:
            manager.close()
    # Release the failed animation before bringing up a small independent server.
    if failure is not None:
        watchdog = getattr(app, 'watchdog', None)
        if app is not None:
            app.current_module = app.clock_module = app.web_manager = None
        app = manager = None
        for name in tuple(sys.modules):
            if name == 'clockpit' or name.startswith('animations.'):
                del sys.modules[name]
        gc.collect()
        store.service(True)
        serve(config, store, failure, watchdog=watchdog)
