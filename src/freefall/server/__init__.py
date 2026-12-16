"""WebSocket sessions and an owner-only local control channel."""

import asyncio
import json
import os
import signal
import struct
from http import HTTPStatus
from pathlib import Path

from websockets.asyncio.server import serve as listen
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response

from .. import auth, unixsock

from .dispatch import DryRunOnly
from .session import Session


def socket_path(port):
    directory = Path.home() / ".freefall"
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("~/.freefall must be private (0700)")
    return directory / f"control-{port}.sock"


class Hub:
    """`token` is the per-run access token. None disables the check, which only
    tests that talk over a private unix socket do; `serve` always sets one."""

    def __init__(self, cfg, token=None):
        self.cfg = cfg
        self.token = token
        self.sessions = set()

    def authorized(self, headers):
        return self.token is None or auth.valid(auth.bearer(headers.get("Authorization")), self.token)

    def process_request(self, connection, request):
        """Runs before the WebSocket handshake: 401 without the right token, so
        an unauthenticated client never reaches the session code."""
        if self.authorized(request.headers):
            return None
        response = connection.respond(HTTPStatus.UNAUTHORIZED, "Missing or wrong token\n")
        response.headers["WWW-Authenticate"] = "Bearer"
        return response

    async def websocket(self, ws):
        if not self.authorized(ws.request.headers):  # defense in depth
            await ws.close(1008, "unauthorized")
            return
        if ws.request.path != "/v1/session":
            await ws.close(1008, "expected /v1/session")
            return
        s = Session(self.cfg, ws)
        try:
            raw = await asyncio.wait_for(ws.recv(), 10)
            if not isinstance(raw, str):
                raise ValueError
            first = json.loads(raw)
            if not isinstance(first["data"], dict):
                raise ValueError
            if first["type"] != "session.create":
                raise ValueError
            await s.create(first["data"])
            self.sessions.add(s)
            async for msg in ws:
                try:
                    await s.receive(msg)
                except DryRunOnly as exc:
                    await s.emit("error", code="dry_run_only", message=str(exc))
                except (
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                    RecursionError,
                    OverflowError,
                    SyntaxError,
                    struct.error,
                    OSError,
                ):
                    await s.emit(
                        "error",
                        code="bad_event",
                        message="Invalid event or busy session",
                    )
        except (ValueError, TypeError, KeyError, IndexError, RecursionError, TimeoutError):
            await ws.close(1008, "invalid session.create or missing consent")
        except ConnectionClosed:
            pass
        finally:
            self.sessions.discard(s)
            await s.close()

    async def control(self, reader, writer):
        try:
            req = json.loads(await asyncio.wait_for(reader.readline(), 5))
            if not isinstance(req, dict):
                raise ValueError("bad request")
            presented = req.pop("token", None)
            if self.token is not None and not auth.valid(presented, self.token):
                raise ValueError("unauthorized")
            if not self.sessions:
                result = {"offline": True}
            elif len(self.sessions) > 1:
                raise ValueError("connect only one app for MCP control")
            else:
                result = {"value": await next(iter(self.sessions)).call(**req)}
        except ValueError as exc:
            result = {"error": str(exc)}
        except Exception:
            result = {"error": "control request failed"}
        try:
            writer.write(json.dumps(result).encode() + b"\n")
            await writer.drain()
        finally:
            writer.close()


async def serve(host, port, cfg):
    """Listen for app sessions. A fresh token is issued once the port is bound
    (so a second brain on a busy port cannot clobber the first one's token
    file) and its file is removed on exit, including on SIGTERM."""
    hub = Hub(cfg, auth.new_token())
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass
    async with listen(
        hub.websocket, host, port, max_size=8 << 20, origins=[None], process_request=hub.process_request
    ) as listener:
        bound = listener.sockets[0].getsockname()[1]
        with auth.issued("brain", bound, hub.token):
            async with await unixsock.start_server(hub.control, socket_path(bound)):
                await stop.wait()
