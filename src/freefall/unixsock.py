"""Unix-domain sockets that work even when the path exceeds sun_path (104 bytes on macOS, 108 on Linux).

Long paths are bound/connected by name relative to their directory, after a brief chdir. The cwd is
process-wide, so the switch is serialized by a lock and always restored.
"""

import asyncio
import os
import socket
import stat
import threading

_LIMIT = 100  # under both platform limits, leaving room for the NUL
_lock = threading.Lock()


def _call(sock, method, path):
    path = os.fspath(path)
    if len(os.fsencode(path)) < _LIMIT:
        return getattr(sock, method)(path)
    directory, name = os.path.split(os.path.abspath(path))
    with _lock:
        saved = os.open(".", os.O_RDONLY)
        try:
            os.chdir(directory)
            try:
                return getattr(sock, method)(name)
            finally:
                os.fchdir(saved)
        finally:
            os.close(saved)


def bind(sock, path):
    _call(sock, "bind", path)


def connect(sock, path):
    _call(sock, "connect", path)


async def start_server(callback, path, **kwargs):
    """asyncio.start_unix_server for any path length (replaces a stale socket file like asyncio does)."""
    path = os.fspath(path)
    try:
        if stat.S_ISSOCK(os.lstat(path).st_mode):
            os.unlink(path)
    except FileNotFoundError:
        pass
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        bind(sock, path)
    except BaseException:
        sock.close()
        raise
    return await asyncio.start_unix_server(callback, sock=sock, **kwargs)


async def open_connection(path, **kwargs):
    """asyncio.open_unix_connection for any path length."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        connect(sock, path)  # unix connects complete immediately; failures raise like asyncio's
        sock.setblocking(False)
    except BaseException:
        sock.close()
        raise
    return await asyncio.open_unix_connection(sock=sock, **kwargs)
