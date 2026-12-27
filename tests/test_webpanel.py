"""Firmware update integrity, recovery, authentication and real HTTP regressions."""
import binascii
import builtins
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from core import portal, webfiles, webhttp
from core.display import MatrixDisplay
from core.live import FrameFeed, LiveController, flush_status
from core.webfiles import UpdateStore, source_path
from tools.panel_preview import PreviewRenderer, preview_controller

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = 'test-clockpit-password'


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for directory in ('animations', 'core'):
            (self.root / directory).mkdir()
        (self.root / 'clockpit.py').write_bytes(b'original = True\n')
        (self.root / 'secrets.py').write_bytes(b'private = True\n')
        (self.root / 'main.py').write_bytes(b'protected = True\n')
        self.store = UpdateStore(self.root.as_posix())

    def upload(self, path='clockpit.py', data=b'updated = True\n'):
        upload = self.store.begin(path, len(data), '%08x' % (binascii.crc32(data) & 0xffffffff))
        for i in range(0, len(data), 37):
            upload.write(data[i:i + 37])
        upload.finish()


class UpdateTests(StoreCase):
    def test_only_allowed_sources_and_protected_recovery_files(self):
        for path in ('../main.py', 'secrets.py', 'core/../secrets.py', '/clockpit.py',
                     'core\\init.py', 'animations/a/b.py', 'core/webhttp.py', 'main.py'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                source_path(path, True)
        self.assertEqual(source_path('core/webhttp.py'), 'core/webhttp.py')
        listing = {item['path']: item for item in self.store.files()}
        self.assertNotIn('secrets.py', listing)
        self.assertFalse(listing['main.py']['editable'])

    def test_commit_backup_repeated_update_and_restore(self):
        original = (self.root / 'clockpit.py').read_bytes()
        self.upload()
        self.upload(data=b'another = 2\n')
        self.assertEqual((self.root / 'clockpit.py.bak').read_bytes(), original)
        self.assertEqual(self.store.state()['pending'], ['clockpit.py'])
        self.store.restore('clockpit.py')
        self.assertEqual((self.root / 'clockpit.py').read_bytes(), original)
        self.store.confirm()
        self.assertEqual(self.store.state()['pending'], [])
        self.assertTrue((self.root / 'clockpit.py.bak').exists())

    def test_bad_crc_and_partial_receive_never_replace_code(self):
        for data, length, checksum in ((b'bad', 3, '00000000'), (b'a', 10, '00000000')):
            upload = self.store.begin('clockpit.py', length, checksum)
            upload.write(data)
            with self.assertRaises(ValueError):
                upload.finish()
            upload.abort()
            self.assertEqual((self.root / 'clockpit.py').read_bytes(), b'original = True\n')
            self.assertFalse((self.root / 'clockpit.py.upload').exists())
            self.assertEqual(self.store.state()['pending'], [])

    def test_size_binary_and_concurrent_upload_limits(self):
        for size in (0, 32769):
            with self.assertRaises(ValueError):
                self.store.begin('clockpit.py', size, '00000000')
        upload = self.store.begin('clockpit.py', 2, '00000000')
        with self.assertRaises(ValueError):
            self.store.begin('clockpit.py', 2, '00000000')
        with self.assertRaises(ValueError):
            upload.write(b'\x00a')
        upload.abort()

    def test_interrupted_rename_recovers_backup_and_removes_orphan(self):
        original_rename = webfiles.os.rename
        def lose_power(src, dest):
            if src.endswith('.upload'):
                raise OSError('simulated power failure')
            return original_rename(src, dest)
        with patch.object(webfiles.os, 'rename', side_effect=lose_power):
            with self.assertRaises(OSError):
                self.upload()
        self.assertFalse((self.root / 'clockpit.py').exists())
        (self.root / 'animations/orphan.py.upload').write_bytes(b'partial')
        UpdateStore(self.root.as_posix()).recover()
        self.assertEqual((self.root / 'clockpit.py').read_bytes(), b'original = True\n')
        self.assertEqual((self.root / 'clockpit.py.bak').read_bytes(), b'original = True\n')
        self.assertFalse((self.root / 'animations/orphan.py.upload').exists())
        # Retrying after recovery must retain the original baseline.
        self.store.active = None
        self.upload()
        self.assertEqual((self.root / 'clockpit.py.bak').read_bytes(), b'original = True\n')

    def test_trial_and_registration_wait_for_confirmed_boot(self):
        self.upload('animations/mod_custom.py', b'class Custom: pass\n')
        self.store.confirm()
        self.store.register('animations/mod_custom.py', 'Custom', 'My animation')
        self.assertTrue(self.store.state()['registry_pending'])
        self.assertEqual(self.store.modules()[0]['label'], 'My animation')
        self.store.trial()
        self.assertTrue(self.store.state()['trial'])
        self.store.confirm()
        self.assertFalse(self.store.state()['registry_pending'])
        self.assertFalse(self.store.state()['trial'])
        self.store.service(True)
        self.assertTrue(self.store.state()['service'])

    def test_legacy_crc_fallback_supports_incremental_chunks(self):
        data = bytes(range(256)) * 3
        with patch.object(webfiles, 'binascii', SimpleNamespace()):
            first = webfiles.crc32(data[:123])
            self.assertEqual(webfiles.crc32(data[123:], first), binascii.crc32(data))


class HTTPTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.manager = portal.Manager(PASSWORD, preview_controller(), self.store,
                                      host='127.0.0.1', port=0,
                                      index=str(ROOT / 'web/index.html'), preview=True)
        self.stop = threading.Event()
        self.errors = []
        def run():
            try:
                while not self.stop.is_set():
                    self.manager.poll()
                    time.sleep(.001)
            except BaseException as error:
                self.errors.append(error)
        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()
        self.addCleanup(self.cleanup_server)

    def cleanup_server(self):
        self.stop.set()
        self.worker.join(2)
        self.manager.close()
        self.assertFalse(self.worker.is_alive())
        self.assertEqual(self.errors, [])

    def request(self, method='GET', path='/api/status', body=b'', key=PASSWORD, extra='', fragment=False):
        auth = '' if key is None else 'X-Clockpit-Key: %s\r\n' % key
        raw = ('%s %s HTTP/1.1\r\nHost: localhost\r\n%sContent-Length: %d\r\n%s\r\n' % (
            method, path, auth, len(body), extra)).encode() + body
        with socket.create_connection(('127.0.0.1', self.manager.server.port), timeout=3) as conn:
            conn.settimeout(5)
            for i in range(0, len(raw), 13 if fragment else 4096):
                conn.sendall(raw[i:i + (13 if fragment else 4096)])
                if fragment:
                    time.sleep(.001)
            response = bytearray()
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                response.extend(chunk)
                header, separator, content = bytes(response).partition(b'\r\n\r\n')
                if separator:
                    expected = next(int(line.split(b':', 1)[1]) for line in header.split(b'\r\n')
                                    if line.lower().startswith(b'content-length:'))
                    if len(content) == expected:
                        break
        head, _, data = bytes(response).partition(b'\r\n\r\n')
        return int(head.split(b' ')[1]), data

    def post(self, path, data):
        return self.request('POST', path, json.dumps(data).encode())

    def test_public_page_and_authenticated_api_without_secret_disclosure(self):
        code, body = self.request(path='/', key=None)
        self.assertEqual(code, 200)
        self.assertIn(b'Clockpit', body)
        self.assertNotIn(PASSWORD.encode(), body)
        self.assertEqual(self.request(key=None)[0], 401)
        self.assertEqual(self.request(key='incorrect')[0], 401)
        code, data = self.request(fragment=True)
        self.assertEqual(code, 200)
        self.assertEqual(len(json.loads(data)['modules']), 18)
        code, data = self.request(path='/api/files')
        self.assertNotIn('secrets.py', data.decode())

    def test_authenticated_live_status_is_opt_in_and_respects_pause(self):
        renderer = PreviewRenderer(self.manager)
        renderer.poll()
        path = '/api/status?live=1'
        self.assertEqual(self.request(path=path, key=None)[0], 401)
        self.assertEqual(self.request(path=path, extra='Origin: http://other\r\n')[0], 403)
        self.assertNotIn('screen', json.loads(self.request()[1]))
        first = json.loads(self.request(path=path)[1])
        self.assertIn(first['clock_seconds'], range(86400))
        screen = first['screen']
        self.assertEqual(screen['order'], [1, 0, 2])
        self.assertEqual(len(screen['frames']), 1)
        data = binascii.a2b_base64(screen['frames'][0][1])
        self.assertEqual(len(data), 768)
        self.assertTrue(any(data))
        self.assertEqual(self.post('/api/pause', {'paused': True})[0], 200)
        renderer.poll()
        self.assertEqual(screen, json.loads(self.request(path=path)[1])['screen'])
        after = path + '&after=' + str(screen['seq'])
        self.assertEqual(json.loads(self.request(path=after)[1])['screen']['frames'], [])
        self.assertEqual(self.post('/api/pause', {'paused': False})[0], 200)
        self.assertEqual(self.post('/api/control', {'module': 3, 'mode': 2})[0], 200)
        renderer.poll()
        self.assertNotEqual(screen, json.loads(self.request(path=after)[1])['screen'])
        self.manager.controller = None
        self.assertNotIn('screen', json.loads(self.request(path=path)[1]))

    def test_device_measurements_are_private_and_not_fabricated_in_demo(self):
        PreviewRenderer(self.manager)
        path = '/api/status?hardware=1'
        self.assertEqual(self.request(path=path, key=None)[0], 401)
        self.assertEqual(self.request(path=path, extra='Origin: http://other\r\n')[0], 403)
        data = json.loads(self.request(path=path)[1])
        self.assertFalse({'screen', 'hardware', 'temperature_c'}.intersection(data))

    def test_compact_preview_requires_opt_in_and_authentication(self):
        renderer = PreviewRenderer(self.manager)
        path = '/api/status?live=1&pack=4'
        self.assertEqual(self.request(path=path, key=None)[0], 401)
        self.assertNotIn('screen', json.loads(self.request(path='/api/status?pack=4')[1]))
        for value in (255, 15, 0, 9, 16):
            self.assertEqual(self.post('/api/control', {'brightness': value})[0], 200)
            renderer.poll()
            regular = json.loads(self.request(path='/api/status?live=1')[1])['screen']['frames'][0]
            compact = json.loads(self.request(path=path)[1])['screen']['frames'][0]
            self.assertEqual(len(regular), 2)
            if value <= 15:
                self.assertEqual(compact[2], 4)
                self.assertEqual(len(compact[1]), 512)
                decoded = bytes(c for v in binascii.a2b_base64(compact[1]) for c in (v >> 4, v & 15))
                self.assertEqual(decoded, binascii.a2b_base64(regular[1]))
            else:
                self.assertEqual(regular, compact)

    def test_preview_never_imports_custom_modules(self):
        renderer = PreviewRenderer(self.manager)
        renderer.poll()
        renderer.app.modules.insert(-1, ('animations.mod_untrusted', 'Unknown', 16, 16))
        renderer.app.selected_module = len(renderer.app.modules) - 2
        with patch('tools.panel_preview.importlib.import_module', side_effect=AssertionError):
            renderer.poll()
        self.assertEqual(renderer.display.pixels.snapshot()['frames'], [])

    def test_flight_effects_require_the_matching_active_scene_and_authentication(self):
        renderer = PreviewRenderer(self.manager)
        renderer.poll()
        path = '/api/control'
        self.assertEqual(self.request('POST', path, b'{"effect":"boost"}', key=None)[0], 401)
        self.assertEqual(self.post(path, {'effect': 'boost'})[0], 400)
        for module, name, active in ((15, 'portal', 'opening'), (16, 'boost', 'boosting')):
            self.assertEqual(self.post(path, {'module': module, 'mode': 2, 'brightness': 9})[0], 200)
            renderer.poll()
            status = json.loads(self.request()[1])
            self.assertEqual(status['effect'], name)
            if name == 'boost':
                self.assertEqual(status['section'], 'neon')
            self.assertEqual(self.post(path, {'effect': name, 'brightness': 99})[0], 400)
            self.assertEqual(self.post(path, {'effect': 'other'})[0], 400)
            self.assertEqual(self.post(path, {'effect': name})[0], 200)
            self.assertEqual(self.post(path, {'effect': name})[0], 400)
            status = json.loads(self.request()[1])
            self.assertEqual(status['effect'], active)
            self.assertEqual((status['module'], status['mode'], status['brightness']), (module, 2, 9))
            self.assertFalse(status['pending'])
            self.assertEqual(self.post('/api/pause', {'paused': True})[0], 200)
            self.assertNotIn('effect', json.loads(self.request()[1]))
            self.assertEqual(self.post(path, {'effect': name})[0], 400)
            self.assertEqual(self.post('/api/pause', {'paused': False})[0], 200)

    def test_studio_clips_share_authentication_and_do_not_touch_files(self):
        renderer = PreviewRenderer(self.manager)
        renderer.poll()
        original = self.store.files()
        payload = {'studio': {'kind': 'text', 'step': 80, 'seconds': 30,
                              'data': binascii.b2a_base64(bytes([255, 0, 0] + [1, 0] * 320)).decode().strip()}}
        body = json.dumps(payload).encode()
        self.assertLess(len(body), 1024)
        self.assertEqual(self.request('POST', '/api/control', body, key=None)[0], 401)
        self.assertEqual(self.request('POST', '/api/control', body, extra='Origin: http://other\r\n')[0], 403)
        self.assertIsNone(self.manager.controller.clip)
        self.assertEqual(self.request('POST', '/api/control', body, fragment=True)[0], 200)
        status = json.loads(self.request()[1])
        self.assertEqual(status['studio']['kind'], 'text')
        self.assertNotIn('data', status['studio'])
        self.assertFalse(status['restart_required'])
        self.assertEqual(self.post('/api/control', {'studio': None})[0], 200)
        self.assertIsNone(self.manager.controller.clip)
        self.assertEqual(self.post('/api/pause', {'paused': True})[0], 200)
        self.assertEqual(self.post('/api/control', payload)[0], 400)
        self.assertEqual(self.store.files(), original)
        self.assertFalse(self.store.state()['pending'])

    def test_proxy_token_is_separate_optional_and_checks_origin(self):
        token = 'example_' * 6
        header = 'X-Clockpit-Proxy-Key: %s\r\n' % token
        self.assertEqual(self.request(key=None, extra=header)[0], 401)
        self.manager.server.proxy_token = token
        self.assertEqual(self.request(key=None)[0], 401)
        self.assertEqual(self.request(key=token)[0], 401)
        self.assertEqual(self.request(key=None, extra=header.replace('example', 'invalid'))[0], 401)
        self.assertEqual(self.request(key=None, extra=header + 'Origin: http://evil.example\r\n')[0], 403)
        status, body = self.request(key=None, extra=header)
        self.assertEqual(status, 200)
        self.assertNotIn(token.encode(), body)
        self.assertEqual(self.request()[0], 200)

    def test_origin_protection_and_mutation_requires_key(self):
        self.assertEqual(self.request(extra='Origin: http://evil.example\r\n')[0], 403)
        for method, path in (('PUT', '/api/file?path=clockpit.py'),
                             ('POST', '/api/restore'), ('POST', '/api/restart')):
            self.assertEqual(self.request(method, path, b'{}', key=None)[0], 401)
        self.assertEqual(self.request(extra='Origin: http://localhost\r\n')[0], 200)

    def test_fragmented_upload_download_backup_and_pending_control_guard(self):
        data = b'new_value = 42\n' * 120
        checksum = '%08x' % binascii.crc32(data)
        code, _ = self.request('PUT', '/api/file?path=clockpit.py', data,
                               extra='X-CRC32: %s\r\n' % checksum, fragment=True)
        self.assertEqual(code, 200)
        self.assertEqual(self.request(path='/api/file?path=clockpit.py')[1], data)
        self.assertEqual(self.request(path='/api/file?path=clockpit.py&backup=1')[1], b'original = True\n')
        self.assertTrue(self.manager.paused)
        self.assertEqual(self.post('/api/control', {'module': 1})[0], 400)
        self.assertEqual(self.post('/api/pause', {'paused': False})[0], 400)
        self.assertEqual(self.post('/api/restore', {'path': 'clockpit.py'})[0], 200)
        self.assertEqual((self.root / 'clockpit.py').read_bytes(), b'original = True\n')

    def test_crc_mismatch_traversal_missing_file_and_request_limits(self):
        self.assertEqual(self.request('PUT', '/api/file?path=clockpit.py', b'hello',
                                     extra='X-CRC32: 00000000\r\n')[0], 400)
        self.assertFalse((self.root / 'clockpit.py.upload').exists())
        self.assertEqual((self.root / 'clockpit.py').read_bytes(), b'original = True\n')
        for path in ('..%2Fsecrets.py', 'secrets.py', 'core%2F..%2Fsecrets.py'):
            self.assertEqual(self.request(path='/api/file?path=' + path)[0], 400)
        self.assertEqual(self.request(path='/api/file?path=core/missing.py')[0], 404)
        self.assertEqual(self.post('/api/restore', {'path': 'clockpit.py'})[0], 400)
        self.assertEqual(self.request('POST', '/api/control', b'x' * 1025)[0], 413)
        self.assertEqual(self.request(extra='X-Padding: ' + 'a' * 2100 + '\r\n')[0], 431)
        self.assertEqual(self.request(extra='Transfer-Encoding: chunked\r\n')[0], 400)

    def test_disconnected_upload_is_removed_and_original_remains(self):
        conn = socket.create_connection(('127.0.0.1', self.manager.server.port), timeout=3)
        conn.sendall(('PUT /api/file?path=clockpit.py HTTP/1.1\r\nHost: localhost\r\n'
                      'X-Clockpit-Key: %s\r\nX-CRC32: 00000000\r\n'
                      'Content-Length: 1000\r\n\r\npartial' % PASSWORD).encode())
        time.sleep(.04)
        conn.close()
        time.sleep(.04)
        self.assertIsNone(self.store.active)
        self.assertFalse((self.root / 'clockpit.py.upload').exists())
        self.assertEqual((self.root / 'clockpit.py').read_bytes(), b'original = True\n')

    def test_maximum_upload_uses_bounded_chunks(self):
        data = b'#' + b'x' * 32766 + b'\n'
        sizes = []
        original = webfiles.Upload.write
        def write(upload, chunk):
            sizes.append(len(chunk))
            return original(upload, chunk)
        with patch.object(webfiles.Upload, 'write', write):
            code, _ = self.request('PUT', '/api/file?path=clockpit.py', data,
                                   extra='X-CRC32: %08x\r\n' % binascii.crc32(data))
        self.assertEqual(code, 200)
        self.assertEqual(sum(sizes), 32768)
        self.assertLessEqual(max(sizes), 512)
        self.assertEqual((self.root / 'clockpit.py').read_bytes(), data)


class ManagerTests(StoreCase):
    def test_fixed_port_on_lwip_socket_without_getsockname(self):
        listener = Mock(spec=['setsockopt', 'bind', 'listen', 'setblocking', 'close'])
        with patch.object(webhttp.socket, 'socket', return_value=listener):
            server = webhttp.HTTPServer(None, PASSWORD, port=8080)
        self.addCleanup(server.close)
        listener.bind.assert_called_once_with(('0.0.0.0', 8080))
        self.assertEqual(server.port, 8080)

    def manager(self):
        manager = portal.Manager(PASSWORD, preview_controller(), self.store,
                                  host='127.0.0.1', port=0, preview=True)
        self.addCleanup(manager.close)
        return manager

    def test_controls_validate_entire_command_before_mutation(self):
        controller = preview_controller()
        for data in ({'module': 99}, {'brightness': True}, {'mode': '1'},
                     {'unknown': 1}, {'module': 2, 'brightness': -1}):
            with self.assertRaises(ValueError):
                controller.control(data)
        self.assertEqual(controller.status()['module'], 0)
        controller.control({'module': 3, 'brightness': 60, 'mode': 2})
        self.assertEqual(controller.status()['module'], 3)
        self.assertEqual(controller.status()['brightness'], 60)
        self.assertEqual(controller.status()['mode'], 2)

    def test_confirm_only_after_several_frames_and_five_seconds(self):
        self.upload()
        self.store.trial()
        manager = self.manager()
        manager.uptime = 4999
        for _ in range(6):
            manager.frame_done()
        self.assertTrue(self.store.state()['trial'])
        manager.uptime = 5000
        manager.frame_done()
        self.assertFalse(self.store.state()['trial'])
        self.assertEqual(self.store.state()['pending'], [])

    def test_restart_waits_for_response_and_survives_tick_wrap(self):
        manager = self.manager()
        manager.restart = Mock()
        period = 1 << 30
        ticks = [period - 100]
        difference = lambda end, start: (end - start + period // 2) % period - period // 2
        with patch.object(portal, 'now_ms', lambda: ticks[0]), patch.object(portal, 'diff_ms', difference):
            manager.last_tick = manager.last_poll = ticks[0]
            manager.request('POST', '/api/restart', {'mode': 'service'}, {})
            ticks[0] = 649
            manager.poll()
            manager.restart.assert_not_called()
            ticks[0] = 650
            manager.poll()
            manager.restart.assert_called_once()
        self.assertTrue(self.store.state()['service'])

    def test_stalled_client_timeout_cleans_up_staging(self):
        manager = self.manager()
        client = webhttp.Client(manager.server, Mock())
        manager.server.client = client
        client.upload = self.store.begin('clockpit.py', 5, '00000000')
        client.upload.write(b'a')
        with patch.object(webhttp, 'now_ms', return_value=client.last_activity + 10001):
            manager.server.poll()
        self.assertIsNone(manager.server.client)
        self.assertIsNone(self.store.active)
        self.assertFalse((self.root / 'clockpit.py.upload').exists())

    def test_partial_socket_writes_preserve_exact_response(self):
        manager = self.manager()
        output = bytearray()
        conn = Mock()
        def send(data):
            output.extend(data[:7])
            return len(data[:7])
        conn.send.side_effect = send
        client = webhttp.Client(manager.server, conn)
        manager.server.client = client
        client.reply(200, {'hello': 'world'})
        while not client.closed:
            client.poll()
        head, _, body = bytes(output).partition(b'\r\n\r\n')
        self.assertEqual(json.loads(body), {'hello': 'world'})
        self.assertIn(('Content-Length: %d' % len(body)).encode(), head)

    def test_live_flush_is_bounded_and_yields_if_socket_would_block(self):
        manager = self.manager()
        conn = Mock()
        client = webhttp.Client(manager.server, conn)
        manager.server.client = client
        client.path = '/api/status'
        client.reply(200, {'large': 'x' * 6000})
        conn.send.side_effect = BlockingIOError(11, 'not ready')
        flush_status(manager.server)
        self.assertEqual(conn.send.call_count, 1)
        self.assertFalse(client.closed)
        conn.send.side_effect = lambda data: 1
        flush_status(manager.server)
        self.assertEqual(conn.send.call_count, 17)
        conn.send.side_effect = len
        flush_status(manager.server)
        self.assertTrue(client.closed)


class MeasurementTests(unittest.TestCase):
    def setUp(self):
        self.adc = Mock()
        self.adc.read_u16.return_value = round(.706 * 65535 / 3.3)
        self.machine = SimpleNamespace(ADC=Mock(return_value=self.adc), Pin=Mock())
        self.machine.ADC.CORE_TEMP = 4
        self.machine.Pin.return_value.value.return_value = 0
        self.wlan = Mock()
        self.wlan.status.return_value = -56
        self.client = SimpleNamespace(method='GET', path='/api/status', query={})
        manager = SimpleNamespace(controller=preview_controller(), paused=False, preview=False,
                                  server=SimpleNamespace(client=self.client), network=self.wlan)
        app = manager.controller.app
        app.health = SimpleNamespace(free_after_gc=95120, minimum_free_after_gc=71008)
        app.ledControlPin = 20
        app.button_pins = (4, 17, 26)
        app.read_buttons = Mock(return_value=4)
        app.button_presses = [2, 0, 3]
        self.now = 8190
        for context in (
            patch.dict(sys.modules, machine=self.machine),
            patch('core.live.sys', SimpleNamespace(platform='rp2', implementation=sys.implementation)),
            patch('gc.mem_alloc', return_value=30000, create=True),
            patch('gc.mem_free', return_value=90000, create=True),
            patch('core.live.ticks_ms', side_effect=lambda: self.now),
            patch('core.live.ticks_diff', side_effect=lambda a, b: (a - b + 4096) % 8192 - 4096),
        ):
            context.start()
            self.addCleanup(context.stop)
        pixels = SimpleNamespace(buf=bytearray(768), ORDER=(1, 0, 2), bpp=3, write=Mock())
        self.live = LiveController(manager, pixels)

    def test_temperature_is_averaged_cached_and_wrap_safe(self):
        self.machine.ADC.assert_called_once_with(4)
        self.adc.read_u16.side_effect = [self.adc.read_u16.return_value + d for d in (-90, 90)] * 8
        info = self.live.status()
        self.assertAlmostEqual(info['temperature_c'], 27, places=1)
        self.assertNotIn('hardware', info)
        self.now = 1997
        self.live.status()
        self.assertEqual(self.adc.read_u16.call_count, 16)
        self.now = 1998
        self.adc.read_u16.side_effect = None
        self.adc.read_u16.return_value = round((.706 - 10 * .001721) * 65535 / 3.3)
        self.assertAlmostEqual(self.live.status()['temperature_c'], 37, places=1)
        self.wlan.status.assert_not_called()
        self.machine.Pin.assert_not_called()
        self.live.app.read_buttons.assert_not_called()

    def test_hardware_is_opt_in_read_only_and_reports_live_inputs(self):
        self.client.query = {'hardware': '1'}
        self.client.method = 'POST'
        self.assertNotIn('hardware', self.live.status())
        self.adc.read_u16.assert_not_called()
        self.client.method = 'GET'
        data = self.live.status()
        self.assertNotIn('screen', data)
        h = data['hardware']
        self.assertEqual((h['buttons'], h['presses'], h['led_pin']), (4, [2, 0, 3], 20))
        self.assertEqual(h['button_pins'], (4, 17, 26))
        self.assertEqual((h['heap_bytes'], h['after_gc_bytes'], h['min_gc_bytes']), (120000, 95120, 71008))
        self.assertIs(h['vbus'], False)
        self.assertEqual(h['rssi_dbm'], -56)
        self.live.app.read_buttons.return_value = 0
        self.assertEqual(self.live.status()['hardware']['buttons'], 0)
        self.wlan.status.assert_called_once_with('rssi')
        self.machine.Pin.assert_called_once_with('WL_GPIO2')
        self.machine.Pin.return_value.value.assert_called_once_with()
        self.live.feed.pixels.write.assert_not_called()

    def test_unavailable_measurements_do_not_block_or_leave_stale_values(self):
        self.client.query = {'hardware': '1', 'live': '1'}
        self.live.feed.write()
        self.assertTrue(self.live.status()['hardware']['rssi_dbm'])
        self.now = 2000
        self.wlan.status.side_effect = OSError()
        self.machine.Pin.side_effect = ValueError()
        self.adc.read_u16.side_effect = OSError()
        data = self.live.status()
        self.assertIsNone(data['temperature_c'])
        self.assertIsNone(data['hardware']['vbus'])
        self.assertIsNone(data['hardware']['rssi_dbm'])
        self.assertEqual(data['screen']['seq'], 1)
        self.now = 4000
        self.adc.read_u16.side_effect = None
        self.adc.read_u16.return_value = 65535
        self.assertIsNone(self.live.status()['temperature_c'])


class FrameFeedTests(unittest.TestCase):
    def setUp(self):
        self.pixels = SimpleNamespace(ORDER=(1, 0, 2, 3), bpp=3, buf=bytearray(768), write=Mock())
        self.feed = FrameFeed(self.pixels)

    def test_capture_is_the_hardware_output_including_temporary_overlay(self):
        display = MatrixDisplay(self.feed, 16, 16)
        display.light(0, 0, 0, 255, 0, 96)
        overlay = bytearray(768)
        overlay[0] = 255
        overlay[3:6] = bytes([0, 0, 255])
        display.show_overlay(overlay, 96)
        self.pixels.write.assert_called_once()
        data = binascii.a2b_base64(self.feed.snapshot()['frames'][0][1])
        self.assertEqual(data[45:51], bytes([0, 96, 0, 0, 0, 96]))
        self.assertEqual(self.feed.buf[45:51], bytes([96, 0, 0, 0, 0, 0]))
        self.pixels.write.side_effect = OSError('output failed')
        with self.assertRaises(OSError):
            self.feed.write()
        self.assertEqual(binascii.a2b_base64(self.feed.snapshot()['frames'][0][1]), data)

    def test_ring_wrap_retains_recent_frames_and_always_the_latest_write(self):
        self.assertEqual(self.feed.snapshot()['frames'], [])
        with patch('core.live.ticks_ms', side_effect=[i * 100 for i in range(20)] + [1901, 1902]):
            for i in range(22):
                self.feed.buf[0] = i
                self.feed.write()
        batch = self.feed.snapshot('14')
        self.assertEqual(batch['seq'], 22)
        self.assertEqual([binascii.a2b_base64(f[1])[0] for f in batch['frames']], [16, 17, 18, 19, 21])
        self.assertEqual([f[0] for f in batch['frames']], [0, 100, 100, 100, 2])
        self.assertEqual(self.feed.snapshot('22')['frames'], [])
        for invalid in (None, '', '999999999', 'bad', '-1', '1234567890'):
            frames = self.feed.snapshot(invalid)['frames']
            self.assertEqual(len(frames), 1)
            self.assertEqual(binascii.a2b_base64(frames[0][1])[0], 21)


class LauncherTests(unittest.TestCase):
    def test_panel_is_opt_in_and_rejects_weak_passwords(self):
        secrets = SimpleNamespace(wifi_name='test', wifi_pass='test')
        with patch.dict(sys.modules, {'secrets': secrets}):
            self.assertIsNone(portal.settings())
            secrets.web_password = 'short'
            with self.assertRaises(ValueError):
                portal.settings()
            secrets.web_password = PASSWORD
            self.assertEqual(portal.settings()['password'], PASSWORD)
            secrets.web_enabled = False
            self.assertIsNone(portal.settings())

    def test_proxy_configuration_requires_a_separate_url_safe_token(self):
        config = SimpleNamespace(wifi_name='test', wifi_pass='test', web_password=PASSWORD)
        with patch.dict(sys.modules, {'secrets': config}):
            self.assertEqual(portal.settings()['proxy_token'], '')
            for token in (None, 42, 'x' * 31, 'x' * 129, 'x' * 32 + ' ', 'x' * 32 + '/'):
                config.web_proxy_token = token
                with self.assertRaisesRegex(ValueError, 'web_proxy_token'):
                    portal.settings()
            config.web_proxy_token = 'Ab3_-' * 8
            self.assertEqual(portal.settings()['proxy_token'], config.web_proxy_token)

    def test_short_panel_password_requires_explicit_device_opt_in(self):
        config = SimpleNamespace(wifi_name='test', wifi_pass='test')
        with patch.dict(sys.modules, {'secrets': config}):
            for value in (False, 'False', 1, None):
                config.web_allow_short_password = value
                config.web_password = 'x' * 11
                with self.assertRaisesRegex(ValueError, '12-128'):
                    portal.settings()
            config.web_password = 'x' * 12
            self.assertEqual(portal.settings()['password'], config.web_password)

            config.web_allow_short_password = True
            for length in (8, 11, 12, 128):
                config.web_password = 'x' * length
                self.assertEqual(portal.settings()['password'], config.web_password)
            for invalid in ('x' * 7, 'x' * 129, 'with space', 'tab\there', 'nonascii\xe9', 123):
                config.web_password = invalid
                with self.assertRaisesRegex(ValueError, '8-128'):
                    portal.settings()
            config.web_password = ''
            self.assertIsNone(portal.settings())

    def test_enabled_panel_keeps_wifi_after_failed_ntp(self):
        wlan = Mock()
        stubs = {'network': SimpleNamespace(STA_IF=0, WLAN=Mock(return_value=wlan)),
                 'machine': SimpleNamespace(freq=Mock(return_value=125000000)),
                 'secrets': SimpleNamespace(wifi_name='test', wifi_pass='test'),
                 'ntptime': SimpleNamespace(settime=Mock())}
        namespace = {}
        with patch.dict(sys.modules, stubs):
            exec(compile((ROOT / 'core/init.py').read_text(), 'core/init.py', 'exec'), namespace)
        namespace['connect'] = Mock()
        namespace['set_time'] = Mock(side_effect=OSError('NTP unavailable'))
        self.assertFalse(namespace['run'](keep_wifi=True))
        wlan.active.assert_not_called()

    def test_service_feeds_watchdog_and_closes_server_on_interrupt(self):
        manager, watchdog = Mock(), Mock()
        manager.poll.side_effect = KeyboardInterrupt()
        with patch.object(portal, '_manager', return_value=manager):
            with self.assertRaises(KeyboardInterrupt):
                portal.serve({}, Mock(), watchdog=watchdog)
        watchdog.feed.assert_called_once()
        manager.close.assert_called_once()

    def test_broken_application_reaches_independent_service(self):
        store = Mock()
        store.recover.return_value = {'pending': ['clockpit.py']}
        machine = SimpleNamespace(Pin=Mock(return_value=SimpleNamespace(value=lambda: 1)))
        machine.Pin.IN = machine.Pin.PULL_UP = 0
        config = {'password': PASSWORD}
        original_import = builtins.__import__
        def import_app(name, *args, **kwargs):
            if name == 'clockpit':
                raise SyntaxError('invalid uploaded source')
            return original_import(name, *args, **kwargs)
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(portal, 'settings', return_value=config), \
             patch.object(portal, 'UpdateStore', return_value=store), \
             patch.object(portal, 'serve') as serve, \
             patch.dict(sys.modules, {'machine': machine}), \
             patch('builtins.__import__', side_effect=import_app), \
             patch('builtins.open', Mock(side_effect=OSError('no log'))):
            portal.launch()
        store.trial.assert_called_once()
        store.service.assert_called_once_with(True)
        serve.assert_called_once_with(config, store, 'invalid uploaded source', watchdog=None)

    def test_previous_unconfirmed_trial_does_not_import_application(self):
        store = Mock()
        store.recover.return_value = {'pending': ['clockpit.py'], 'trial': True}
        machine = SimpleNamespace(Pin=Mock(return_value=SimpleNamespace(value=lambda: 1)))
        machine.Pin.IN = machine.Pin.PULL_UP = 0
        with patch.object(portal, 'settings', return_value={'password': PASSWORD}), \
             patch.object(portal, 'UpdateStore', return_value=store), \
             patch.object(portal, 'serve') as serve, patch.dict(sys.modules, {'machine': machine}):
            portal.launch()
        serve.assert_called_once()
        store.trial.assert_not_called()


if __name__ == '__main__':
    unittest.main()
