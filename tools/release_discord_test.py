"""Isolated contract tests with a stand-in for the Discord client: a named pipe on Windows, a socket elsewhere.
Never contact a real Discord client or launch the game."""
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == 'nt'
if WINDOWS:
    import ctypes as c
    from ctypes import wintypes as w
    K = c.WinDLL('kernel32', use_last_error=True)
    K.CreateNamedPipeW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, c.c_void_p]
    K.CreateNamedPipeW.restype = w.HANDLE
    K.ConnectNamedPipe.argtypes = [w.HANDLE, c.c_void_p]
    K.ReadFile.argtypes = [w.HANDLE, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p]
    K.WriteFile.argtypes = K.ReadFile.argtypes
    K.CloseHandle.argtypes = [w.HANDLE]
    K.DisconnectNamedPipe.argtypes = [w.HANDLE]


class Pipe:
    """One place where the game looks for a client; accept() waits for the game."""

    def __init__(self, name):
        self.pipe = K.CreateNamedPipeW(name, 3, 0, 1, 65536, 65536, 0, None)
        assert self.pipe != w.HANDLE(-1).value

    def accept(self):
        assert K.ConnectNamedPipe(self.pipe, None) or c.get_last_error() == 535

    def read(self, size):
        b = c.create_string_buffer(size)
        done = w.DWORD()
        return b.raw[:done.value] if K.ReadFile(self.pipe, b, size, c.byref(done), None) else b''

    def write(self, data):
        done = w.DWORD()
        return bool(K.WriteFile(self.pipe, data, len(data), c.byref(done), None)) and done.value == len(data)

    def close(self):
        K.DisconnectNamedPipe(self.pipe)
        K.CloseHandle(self.pipe)


class Socket:
    def __init__(self, name):
        self.name, self.link = name, None
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(name)
        self.server.listen(1)

    def accept(self):
        self.link = self.server.accept()[0]

    def read(self, size):
        return self.link.recv(size)

    def write(self, data):
        self.link.sendall(data)
        return True

    def close(self):
        self.server.close()
        os.unlink(self.name)
        if self.link:
            self.link.close()


def main():
    prepared = ROOT / 'private/work/rex/src/r3hd_app.h'
    if prepared.is_file():
        host = prepared.read_text(encoding='utf-8')
        assert host.count('void OnShutdown() override') == 1
        assert all(call in host for call in ('m5_input_.Stop();', 'discord_.Stop();', 'icon_.image.Reset();'))
    exe = Path(sys.argv[1]).resolve()
    out = ROOT / 'private/work/release_discord/contracts'
    out.mkdir(parents=True, exist_ok=True)
    results = []
    folder = None if WINDOWS else tempfile.mkdtemp(prefix='r3hd-discord-test-')
    for mode in ('absent', 'normal', 'late', 'restart', 'no_ready', 'oversized', 'malformed', 'refused', 'partial'):
        prefix = (r'\\?\pipe\r3hd-discord-test-' if WINDOWS else folder + '/') + uuid.uuid4().hex + '-'
        seen, errors = [], []
        ready = threading.Event()

        def server():
            try:
                if mode == 'late':
                    ready.set()
                    time.sleep(.18)
                for connection in range(2 if mode == 'restart' else 1):
                    pipe = (Pipe if WINDOWS else Socket)(prefix + '0')
                    ready.set()
                    try:
                        pipe.accept()

                        def read(size):
                            data = b''
                            while len(data) < size:
                                piece = pipe.read(size - len(data))
                                if not piece:
                                    raise EOFError()
                                data += piece
                            return data

                        def frame():
                            op, size = struct.unpack('<II', read(8))
                            return op, read(size)

                        def write(op, payload):
                            data = struct.pack('<II', op, len(payload)) + payload
                            for piece in ([data[:3], data[3:9], data[9:]] if mode == 'partial' else [data]):
                                assert pipe.write(piece)

                        op, data = frame()
                        seen.append(['handshake', json.loads(data)])
                        assert op == 0 and json.loads(data) == {'v': 1, 'client_id': '1561411727084486686'}
                        if mode == 'no_ready':
                            time.sleep(.9)
                            continue
                        if mode == 'oversized':
                            pipe.write(struct.pack('<II', 1, 65537))
                            continue
                        write(1, b'broken' if mode == 'malformed' else b'{"evt": "READY"}')
                        if mode == 'malformed':
                            continue
                        op, data = frame()
                        activity = json.loads(data)
                        seen.append(['activity', activity])
                        assert op == 1 and activity['cmd'] == 'SET_ACTIVITY'
                        a = activity['args']['activity']
                        assert set(a) == {'type', 'timestamps', 'assets'}
                        assert a['assets'] == {'large_image': 'rayman3hd'} and a['type'] == 0
                        assert abs(time.time() - a['timestamps']['start']) < 3
                        if mode == 'restart' and connection == 0:
                            time.sleep(1.1)  # crosses a second: a recomputed timestamp would fail
                            continue
                        if mode == 'refused':
                            write(1, b'{"evt":"ERROR","data":{"code":4006}}')
                            continue
                        write(3, b'ping')
                        assert frame() == (4, b'ping')
                        write(1, b'{"evt":null,"cmd":"SET_ACTIVITY","nonce":"session"}')
                        op, data = frame()
                        assert op == 1 and json.loads(data)['args']['activity'] is None
                        seen.append(['clear', True])
                    finally:
                        pipe.close()
            except Exception as error:
                errors.append(repr(error))
                ready.set()

        thread = None
        if mode != 'absent':
            thread = threading.Thread(target=server, daemon=True)
            thread.start()
            assert ready.wait(2)
        result = subprocess.run([str(exe), prefix, '1750' if mode == 'restart' else '650'],
                                capture_output=True, text=True, timeout=5)
        if thread:
            thread.join(2)
        assert result.returncode == 0, (mode, result.stdout, result.stderr)
        assert not errors and (not thread or not thread.is_alive()), (mode, errors)
        activities = [v for k, v in seen if k == 'activity']
        if mode in ('normal', 'late', 'restart', 'partial'):
            assert len(activities) == (2 if mode == 'restart' else 1), (mode, seen)
            assert len({a['args']['activity']['timestamps']['start'] for a in activities}) == 1
            assert any(k == 'clear' for k, _ in seen)
        results.append({'case': mode, 'pass': True, 'native': json.loads(result.stdout), 'events': seen})
    if folder:
        shutil.rmtree(folder)
    (out / 'results.json').write_bytes((json.dumps(results, indent=2) + '\n').encode())
    print(f'DISCORD_CONTRACT PASS {len(results)}/{len(results)} (fake IPC; no real Discord observation)')


if __name__ == '__main__':
    main()
