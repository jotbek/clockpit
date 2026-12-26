"""Bounded, recoverable source-file updates; independent of animation code."""
import os
import json
import binascii

MAX_FILE = 32768
CHUNK = 512
PROTECTED = ('main.py', 'core/__init__.py', 'core/portal.py',
             'core/webfiles.py', 'core/webhttp.py')


def crc32(data, value=0):
    if hasattr(binascii, 'crc32'):
        return binascii.crc32(data, value) & 0xffffffff
    # Compatibility with older MicroPython builds; uploads run with animation paused.
    value ^= 0xffffffff
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ (0xedb88320 if value & 1 else 0)
    return value ^ 0xffffffff


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def sync():
    if hasattr(os, 'sync'):
        os.sync()


def identifier(value):
    return isinstance(value, str) and bool(value) and (value[0].isalpha() or value[0] == '_') and all(
        c in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_' for c in value)


def source_path(path, writable=False):
    if not isinstance(path, str) or len(path) > 90:
        raise ValueError('Invalid file name.')
    parts = path.split('/')
    valid = path in ('main.py', 'clockpit.py') or (
        len(parts) == 2 and parts[0] in ('core', 'animations')
        and parts[1].endswith('.py') and identifier(parts[1][:-3]))
    if not valid or (writable and path in PROTECTED):
        raise ValueError('This file is protected or outside the project.')
    return path


class UpdateStore:
    def __init__(self, root='.'):
        self.root = root.rstrip('/') or '/'
        self.journal = self.full('.clockpit-update.json')
        self.registry = self.full('.clockpit-modules.json')
        self.active = None

    def full(self, path):
        return self.root.rstrip('/') + '/' + path

    def _read(self, path, default):
        try:
            with open(path) as src:
                text = src.read(8193)
            if len(text) > 8192:
                raise ValueError('Settings file is too large.')
            return json.loads(text)
        except OSError as error:
            if error.args and error.args[0] == 2:
                return default
            raise

    def _save(self, path, value):
        temporary = path + '.new'
        with open(temporary, 'w') as dest:
            dest.write(json.dumps(value))
            dest.flush()
        sync()
        getattr(os, 'replace', os.rename)(temporary, path)
        sync()

    def state(self):
        value = self._read(self.journal, {'pending': [], 'trial': False, 'service': False})
        if not isinstance(value, dict) or not isinstance(value.get('pending'), list):
            raise ValueError('Corrupt update journal; use USB recovery.')
        if len(value['pending']) > 16:
            raise ValueError('Too many pending updates.')
        for path in value['pending']:
            source_path(path, True)
        return value

    def recover(self):
        state = self.state()
        for path in state['pending']:
            target = self.full(path)
            if not exists(target) and exists(target + '.bak'):
                # Preserve the baseline even if another update follows recovery.
                with open(target + '.bak', 'rb') as src, open(target + '.upload', 'wb') as dest:
                    while True:
                        chunk = src.read(CHUNK)
                        if not chunk:
                            break
                        if dest.write(chunk) != len(chunk):
                            raise OSError('Could not restore the complete backup.')
                    dest.flush()
                sync()
                os.rename(target + '.upload', target)
            remove(target + '.upload')
        # An interrupted receive has no journal entry and must never become code.
        for directory in ('', 'animations', 'core'):
            base = self.full(directory)
            try:
                names = os.listdir(base)
            except OSError:
                continue
            for name in names:
                if name.endswith('.py.upload'):
                    remove(base.rstrip('/') + '/' + name)
        sync()
        return state

    def trial(self):
        state = self.state()
        if state['pending'] or state.get('registry_pending'):
            state['trial'] = True
            self._save(self.journal, state)

    def confirm(self):
        state = self.state()
        if state['pending'] or state.get('trial') or state.get('registry_pending'):
            state['pending'] = []
            state['trial'] = False
            state['registry_pending'] = False
            self._save(self.journal, state)

    def service(self, enabled):
        state = self.state()
        state['service'] = bool(enabled)
        state['trial'] = False
        self._save(self.journal, state)

    def files(self):
        result = []
        for directory in ('', 'animations', 'core'):
            try:
                names = sorted(os.listdir(self.full(directory)))
            except OSError:
                continue
            for name in names:
                path = directory + '/' + name if directory else name
                try:
                    source_path(path)
                except ValueError:
                    continue
                stat = os.stat(self.full(path))
                if stat[0] & 0x4000:
                    continue
                result.append({'path': path, 'size': stat[6],
                               'editable': path not in PROTECTED,
                               'backup': exists(self.full(path) + '.bak')})
                if len(result) >= 64:
                    return result
        return result

    def begin(self, path, size, crc):
        source_path(path, True)
        if self.active is not None:
            raise ValueError('Another upload is already in progress.')
        if not 0 < size <= MAX_FILE:
            raise ValueError('File size must be between 1 and 32768 bytes.')
        state = self.state()
        if path not in state['pending'] and len(state['pending']) >= 16:
            raise ValueError('Restart the device before uploading another file.')
        if len(crc) != 8 or any(c not in '0123456789abcdefABCDEF' for c in crc):
            raise ValueError('A valid CRC32 checksum is required.')
        self.active = Upload(self, path, size, int(crc, 16))
        return self.active

    def register(self, path, class_name, label):
        source_path(path, True)
        if not path.startswith('animations/mod_') or not exists(self.full(path)):
            raise ValueError('Select an existing animations/mod_*.py file.')
        if not identifier(class_name) or not isinstance(label, str) or not 1 <= len(label) <= 40:
            raise ValueError('Enter a class name and animation label.')
        items = self._read(self.registry, [])
        if not isinstance(items, list) or len(items) > 20:
            raise ValueError('Invalid custom animation registry.')
        module = path[:-3].replace('/', '.')
        items = [i for i in items if i.get('module') != module]
        if len(items) >= 20:
            raise ValueError('The limit of 20 custom animations has been reached.')
        items.append({'module': module, 'class_name': class_name, 'label': label})
        state = self.state()
        state['registry_pending'] = True
        self._save(self.journal, state)
        self._save(self.registry, items)

    def modules(self):
        items = self._read(self.registry, [])
        if not isinstance(items, list) or len(items) > 20:
            raise ValueError('Invalid custom animation registry.')
        result = []
        for item in items:
            module = item.get('module', '')
            source_path(module.replace('.', '/') + '.py', True)
            if not module.startswith('animations.mod_') or not identifier(item.get('class_name', '')):
                raise ValueError('Invalid animation module.')
            result.append(item)
        return result

    def restore(self, path):
        source_path(path, True)
        backup = self.full(path) + '.bak'
        if not exists(backup):
            raise ValueError('No backup is available for this file.')
        crc = size = 0
        with open(backup, 'rb') as src:
            while True:
                chunk = src.read(CHUNK)
                if not chunk:
                    break
                crc = crc32(chunk, crc)
                size += len(chunk)
        upload = self.begin(path, size, '%08x' % crc)
        try:
            with open(backup, 'rb') as src:
                while True:
                    chunk = src.read(CHUNK)
                    if not chunk:
                        break
                    upload.write(chunk)
            upload.finish()
        except Exception:
            upload.abort()
            raise


class Upload:
    def __init__(self, store, path, size, expected_crc):
        self.store, self.path, self.size = store, path, size
        self.expected_crc = expected_crc
        self.received = self.crc = 0
        self.target = store.full(path)
        self.output = open(self.target + '.upload', 'wb')

    def write(self, chunk):
        if self.received + len(chunk) > self.size or b'\x00' in chunk:
            raise ValueError('Invalid Python file length or contents.')
        if self.output.write(chunk) != len(chunk):
            raise OSError('Could not write the complete upload.')
        self.received += len(chunk)
        self.crc = crc32(chunk, self.crc)

    def finish(self):
        if self.received != self.size or self.crc != self.expected_crc:
            raise ValueError('Incomplete file or CRC32 mismatch; the previous file is preserved.')
        self.output.flush()
        self.output.close()
        self.output = None
        sync()
        state = self.store.state()
        was_pending = self.path in state['pending']
        if not was_pending:
            state['pending'].append(self.path)
        state['trial'] = False
        self.store._save(self.store.journal, state)
        if exists(self.target):
            if was_pending:
                remove(self.target)
            else:
                remove(self.target + '.bak')
                os.rename(self.target, self.target + '.bak')
        os.rename(self.target + '.upload', self.target)
        sync()
        self.store.active = None

    def abort(self):
        if self.output is not None:
            self.output.close()
            self.output = None
        remove(self.target + '.upload')
        self.store.active = None
