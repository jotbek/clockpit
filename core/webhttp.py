"""Small HTTP/1.1 server: one client, bounded buffers and nonblocking sockets."""
import socket
import time
import json
import os
import gc
from core.webfiles import CHUNK, MAX_FILE, source_path

now_ms = getattr(time, 'ticks_ms', lambda: int(time.monotonic() * 1000))
diff_ms = getattr(time, 'ticks_diff', lambda end, start: end - start)
REASONS = {200: 'OK', 204: 'No Content', 400: 'Bad Request', 401: 'Unauthorized',
           403: 'Forbidden', 404: 'Not Found', 405: 'Method Not Allowed',
           408: 'Request Timeout', 413: 'Payload Too Large', 431: 'Headers Too Large',
           500: 'Internal Server Error'}


def would_block(error):
    return bool(error.args) and error.args[0] in (11, 35, 10035)


def same_key(actual, expected):
    if len(actual) != len(expected):
        return False
    result = 0
    for a, b in zip(actual, expected):
        result |= ord(a) ^ ord(b)
    return result == 0


def unquote(value):
    # File names are ASCII; reject malformed encodings instead of normalising paths.
    data = bytearray()
    i = 0
    while i < len(value):
        if value[i] == '%':
            if i + 2 >= len(value):
                raise ValueError('Invalid request URL.')
            data.append(int(value[i + 1:i + 3], 16))
            i += 3
        else:
            data.append(32 if value[i] == '+' else ord(value[i]))
            i += 1
    return data.decode('utf-8')


class HTTPServer:
    def __init__(self, manager, password, host='0.0.0.0', port=80, index='web/index.html'):
        self.manager, self.password, self.index = manager, password, index
        self.proxy_token = ''
        self.listener = socket.socket()
        try:
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listener.bind((host, port))
            self.listener.listen(2)
            self.listener.setblocking(False)
        except Exception:
            self.listener.close()
            raise
        # Pico's lwIP has no getsockname(). Only desktop tests bind port 0.
        self.port = port or self.listener.getsockname()[1]
        self.client = None

    @property
    def uploading(self):
        return self.client is not None and self.client.upload is not None

    def poll(self):
        if self.client is None:
            try:
                conn, _ = self.listener.accept()
            except OSError as error:
                if not would_block(error):
                    raise
                return
            conn.setblocking(False)
            self.client = Client(self, conn)
        client = self.client
        try:
            if diff_ms(now_ms(), client.last_activity) > 10000:
                client.close()
                return
            client.poll()
        except OSError as error:
            if not would_block(error):
                client.close()
        except (ValueError, UnicodeError) as error:
            client.error(400, str(error))
        except Exception:
            gc.collect()
            client.error(500, 'Request failed. The previous file or its backup is preserved.')

    def close(self):
        if self.client is not None:
            self.client.close()
        self.listener.close()


class Client:
    def __init__(self, server, conn):
        self.server, self.conn = server, conn
        self.last_activity = now_ms()
        self.buffer = bytearray()
        self.method = self.path = None
        self.query = {}
        self.headers = {}
        self.remaining = 0
        self.upload = self.input = self.output = None
        self.pending = b''
        self.sending = self.closed = False

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.upload is not None:
            self.upload.abort()
            self.upload = None
        for file in (self.input, self.output):
            if file is not None:
                file.close()
        self.conn.close()
        self.server.client = None

    def error(self, status, message):
        if self.upload is not None:
            self.upload.abort()
            self.upload = None
        if self.sending:
            self.close()
        else:
            self.reply(status, {'error': message})

    def reply(self, status, value=None, file=None, content_type='application/json; charset=utf-8', download=None):
        self.sending = True
        if file is not None:
            self.input = open(file, 'rb')
            size = os.stat(file)[6]
        else:
            self.pending = json.dumps(value).encode('utf-8') if value is not None else b''
            size = len(self.pending)
        extra = ''
        if download:
            extra = 'Content-Disposition: attachment; filename="' + download + '"\r\n'
        head = ('HTTP/1.1 %d %s\r\nContent-Length: %d\r\nContent-Type: %s\r\n'
                'Connection: close\r\nCache-Control: no-store\r\n'
                'X-Content-Type-Options: nosniff\r\nX-Frame-Options: DENY\r\n'
                'Content-Security-Policy: default-src \'self\'; script-src \'self\' \'unsafe-inline\'; '
                'style-src \'self\' \'unsafe-inline\'; connect-src \'self\'; frame-ancestors \'none\'; '
                'base-uri \'none\'; form-action \'self\'\r\n%s\r\n') % (
                    status, REASONS[status], size, content_type, extra)
        self.pending = head.encode() + self.pending
        self.buffer = bytearray()

    def _headers(self):
        boundary = self.buffer.find(b'\r\n\r\n')
        if boundary < 0:
            if len(self.buffer) > 2048:
                self.error(431, 'Request headers are too large.')
            return False
        if boundary > 2048:
            self.error(431, 'Request headers are too large.')
            return False
        lines = bytes(self.buffer[:boundary]).decode('utf-8').split('\r\n')
        self.buffer = self.buffer[boundary + 4:]
        first = lines[0].split(' ')
        if len(first) != 3 or first[2] not in ('HTTP/1.1', 'HTTP/1.0'):
            raise ValueError('Invalid HTTP request.')
        self.method, target, _ = first
        if not target.startswith('/') or len(target) > 256:
            raise ValueError('Invalid request URL.')
        pieces = target.split('?', 1)
        self.path = pieces[0]
        if len(pieces) > 1:
            for pair in pieces[1].split('&'):
                key, _, value = pair.partition('=')
                if key in self.query:
                    raise ValueError('Duplicate query parameter.')
                self.query[key] = unquote(value)
        for line in lines[1:]:
            key, separator, value = line.partition(':')
            key = key.lower().strip()
            if not separator or key in self.headers:
                raise ValueError('Invalid or duplicate header.')
            self.headers[key] = value.strip()
        if 'transfer-encoding' in self.headers:
            raise ValueError('Content-Length is required.')
        self.remaining = int(self.headers.get('content-length', '0'))
        if self.remaining < 0:
            raise ValueError('Invalid content length.')
        if self.path == '/' and self.method == 'GET':
            self.reply(200, file=self.server.index, content_type='text/html; charset=utf-8')
            return False
        if self.path == '/favicon.ico' and self.method == 'GET':
            self.reply(204)
            return False
        proxy = self.server.proxy_token
        if not (same_key(self.headers.get('x-clockpit-key', ''), self.server.password) or
                (proxy and same_key(self.headers.get('x-clockpit-proxy-key', ''), proxy))):
            self.error(401, 'Enter the correct panel password.')
            return False
        origin = self.headers.get('origin')
        if origin is not None and origin != 'http://' + self.headers.get('host', ''):
            self.error(403, 'The request must originate from the Clockpit panel.')
            return False
        if self.method == 'PUT' and self.path == '/api/file':
            if self.remaining > MAX_FILE:
                self.error(413, 'The file size limit is 32 KiB.')
                return False
            self.upload = self.server.manager.store.begin(
                self.query.get('path', ''), self.remaining, self.headers.get('x-crc32', ''))
            self.server.manager.pause_for_update()
        elif self.remaining > 1024:
            self.error(413, 'Request body is too large.')
            return False
        return True

    def _dispatch(self):
        if self.upload is not None:
            path = self.upload.path
            self.upload.finish()
            self.upload = None
            self.reply(200, {'ok': True, 'path': path, 'restart_required': True})
            return
        if self.method == 'GET' and self.path == '/api/file':
            path = source_path(self.query.get('path', ''))
            backup = self.query.get('backup') == '1'
            target = self.server.manager.store.full(path) + ('.bak' if backup else '')
            try:
                os.stat(target)
            except OSError:
                self.error(404, 'File not found.')
                return
            self.reply(200, file=target, content_type='text/plain; charset=utf-8',
                       download=path.split('/')[-1] + ('.bak' if backup else ''))
            return
        payload = json.loads(bytes(self.buffer).decode('utf-8')) if self.buffer else {}
        result = self.server.manager.request(self.method, self.path, payload, self.query)
        if result is None:
            self.error(404, 'Endpoint not found.')
        else:
            self.reply(200, result)

    def poll(self):
        if self.sending:
            if not self.pending and self.input is not None:
                self.pending = self.input.read(CHUNK)
            if self.pending:
                count = self.conn.send(self.pending[:CHUNK])
                if not count:
                    self.close()
                    return
                self.pending = self.pending[count:]
                self.last_activity = now_ms()
            else:
                self.close()
            return
        chunk = self.conn.recv(CHUNK)
        if not chunk:
            self.close()
            return
        self.last_activity = now_ms()
        if self.method is None:
            self.buffer.extend(chunk)
            if not self._headers():
                return
            chunk = bytes(self.buffer)
            self.buffer = bytearray()
        if len(chunk) > self.remaining:
            raise ValueError('Received more data than declared.')
        self.remaining -= len(chunk)
        if self.upload is not None:
            self.upload.write(chunk)
        else:
            self.buffer.extend(chunk)
        if self.remaining == 0:
            self._dispatch()
