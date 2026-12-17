"""Per-run token auth on every local server: WebSocket, control socket, MCP HTTP."""

import asyncio
import json
import os
import stat
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from freefall import auth, server, unixsock
from freefall.config import Config


@asynccontextmanager
async def brain(tmp: Path, monkeypatch):
    """A real `server.serve` on an ephemeral port with a private state dir."""
    from websockets.asyncio.server import serve as listen

    ready = asyncio.get_running_loop().create_future()

    @asynccontextmanager
    async def capture(*args, **kwargs):
        async with listen(*args, **kwargs) as listener:
            ready.set_result(listener.sockets[0].getsockname()[1])
            yield listener

    monkeypatch.setattr(server, "listen", capture)
    monkeypatch.setattr(server, "socket_path", lambda port: tmp / "c.sock")
    monkeypatch.setenv("FREEFALL_STATE_DIR", str(tmp / "state"))
    monkeypatch.delenv("FREEFALL_TOKEN_FILE", raising=False)
    task = asyncio.create_task(server.serve("127.0.0.1", 0, Config()))
    try:
        port = await asyncio.wait_for(ready, 5)
        await asyncio.sleep(0.05)  # the token file is written right after the bind
        yield port, auth.read_brain_token(port)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def uri(port):
    return f"ws://127.0.0.1:{port}/v1/session"


def run(coro_fn, tmp_path, monkeypatch):
    async def main():
        async with brain(tmp_path, monkeypatch) as (port, token):
            await coro_fn(port, token)

    asyncio.run(main())


def test_websocket_rejects_missing_wrong_and_accepts_right_token(tmp_path, monkeypatch):
    async def check(port, token):
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": token}, {"Authorization": "Basic " + token}):
            with pytest.raises(InvalidStatus) as err:
                await connect(uri(port), additional_headers=headers, proxy=None)
            assert err.value.response.status_code == 401
        # Right token: the handshake succeeds and the session code runs.
        async with connect(uri(port), additional_headers={"Authorization": "Bearer " + token}, proxy=None) as ws:
            await ws.send(json.dumps({"type": "session.create", "data": {"mode": "dry-run"}}))
            event = json.loads(await asyncio.wait_for(ws.recv(), 5))
            assert event["type"] == "session.created"

    run(check, tmp_path, monkeypatch)


def test_wrong_token_never_reaches_session_code(tmp_path, monkeypatch):
    async def check(port, token):
        with pytest.raises(InvalidStatus):
            await connect(uri(port), additional_headers={"Authorization": "Bearer " + token[:-1] + "x"}, proxy=None)

    run(check, tmp_path, monkeypatch)


def test_origin_check_still_applies_with_a_valid_token(tmp_path, monkeypatch):
    async def check(port, token):
        with pytest.raises(InvalidStatus) as err:
            await connect(uri(port), origin="https://evil.example", proxy=None,
                          additional_headers={"Authorization": "Bearer " + token})
        assert err.value.response.status_code == 403

    run(check, tmp_path, monkeypatch)


def test_control_socket_needs_the_token(tmp_path, monkeypatch):
    async def ask(payload):
        reader, writer = await unixsock.open_connection(tmp_path / "c.sock")
        writer.write(json.dumps(payload).encode() + b"\n")
        await writer.drain()
        out = json.loads(await reader.readline())
        writer.close()
        return out

    async def check(port, token):
        assert await ask({"op": "tasks"}) == {"error": "unauthorized"}
        assert await ask({"op": "tasks", "token": "nope"}) == {"error": "unauthorized"}
        assert await ask({"op": "tasks", "token": token}) == {"offline": True}  # authorized; no app connected

    run(check, tmp_path, monkeypatch)


def test_token_file_is_private_and_removed_on_exit(tmp_path, monkeypatch):
    seen = {}

    async def check(port, token):
        path = auth.token_path("brain", port)
        seen["path"] = path
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
        assert path.read_text() == token and len(token) >= 43

    run(check, tmp_path, monkeypatch)
    assert not seen["path"].exists()


def test_token_differs_between_runs(tmp_path, monkeypatch):
    tokens = []

    async def check(port, token):
        tokens.append(token)

    run(check, tmp_path, monkeypatch)
    run(check, tmp_path, monkeypatch)
    assert len(tokens) == 2 and tokens[0] != tokens[1]


def test_write_token_is_atomic_0600_even_with_a_loose_umask(tmp_path):
    old = os.umask(0)
    try:
        p = tmp_path / "t"
        auth.write_token(p, "secret")
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
        auth.write_token(p, "again")  # replaces a stale file
        assert p.read_text() == "again"
    finally:
        os.umask(old)


def test_read_token_refuses_group_readable_files_and_symlinks(tmp_path):
    p = tmp_path / "t"
    p.write_text("x")
    p.chmod(0o640)
    with pytest.raises(PermissionError):
        auth.read_token(p)
    p.chmod(0o600)
    assert auth.read_token(p) == "x"
    link = tmp_path / "link"
    link.symlink_to(p)
    with pytest.raises(PermissionError):
        auth.read_token(link)


def test_state_dir_is_created_0700_and_tightened(tmp_path, monkeypatch):
    d = tmp_path / "s"
    monkeypatch.setenv("FREEFALL_STATE_DIR", str(d))
    assert stat.S_IMODE(auth.state_dir().stat().st_mode) == 0o700
    d.chmod(0o755)
    auth.state_dir()
    assert stat.S_IMODE(d.stat().st_mode) == 0o700


def test_valid_and_bearer_helpers():
    assert auth.valid("abc", "abc") and not auth.valid("abd", "abc")
    assert not auth.valid(None, "abc") and not auth.valid("", "") and not auth.valid("abc", None)
    assert auth.bearer("Bearer  tok ") == "tok" and auth.bearer("bearer tok") == "tok"
    assert auth.bearer("Basic tok") is None and auth.bearer("Bearer") is None and auth.bearer(None) is None


def test_mcp_http_gets_a_fresh_private_token(tmp_path, monkeypatch):
    from freefall import mcp

    monkeypatch.setenv("FREEFALL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("FREEFALL_MCP_TOKEN", raising=False)
    seen = []

    def fake_asyncio_run(coro):
        coro.close()
        path = auth.token_path("mcp", 8766)
        seen.append((os.environ["FREEFALL_MCP_TOKEN"], stat.S_IMODE(path.stat().st_mode), path.read_text()))

    monkeypatch.setattr(mcp.asyncio, "run", fake_asyncio_run)
    mcp.run("127.0.0.1:8766")
    mcp.run("127.0.0.1:8766")
    assert seen[0][1] == 0o600 and seen[0][0] == seen[0][2]
    assert seen[0][0] != seen[1][0]
    assert not auth.token_path("mcp", 8766).exists() and "FREEFALL_MCP_TOKEN" not in os.environ


def test_mcp_bridge_sends_the_token_to_the_control_socket(tmp_path, monkeypatch):
    from freefall.mcp import Bridge

    monkeypatch.setenv("FREEFALL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FREEFALL_PORT", "4242")
    auth.write_token(auth.token_path("brain", 4242), "tok123")
    monkeypatch.setattr("freefall.mcp.socket_path", lambda _: str(tmp_path / "c.sock"))
    got = []

    async def main():
        async def handle(reader, writer):
            got.append(json.loads(await reader.readline()))
            writer.write(b'{"value": 7}\n')
            await writer.drain()
            writer.close()

        async with await unixsock.start_server(handle, tmp_path / "c.sock"):
            return await Bridge().call("tasks")

    assert asyncio.run(main()) == 7
    assert got == [{"op": "tasks", "token": "tok123"}]


def test_unix_socket_helpers_handle_paths_longer_than_sun_path(tmp_path):
    deep = tmp_path / ("d" * 60) / ("e" * 60)
    deep.mkdir(parents=True)
    path = deep / "control.sock"
    assert len(str(path)) > 120
    cwd = os.getcwd()

    async def main():
        async def handle(reader, writer):
            writer.write(await reader.readline())
            await writer.drain()
            writer.close()

        async with await unixsock.start_server(handle, path):
            reader, writer = await unixsock.open_connection(path)
            writer.write(b"ping\n")
            await writer.drain()
            reply = await reader.readline()
            writer.close()
            return reply

    assert asyncio.run(main()) == b"ping\n"
    assert os.getcwd() == cwd
