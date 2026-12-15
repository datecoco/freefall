"""Per-run access tokens for every local server the brain opens.

A fresh random token is made each time a server starts and is written to a
file that only this user can read (mode 0600, in a 0700 directory). Clients
(the app, the CLI, the MCP bridge) read that file and present the token; a
process that cannot read it cannot drive the Mac. The file is deleted when the
server exits. The token is never logged or put on a command line.

Protocol (see SECURITY.md):
  WebSocket   Authorization: Bearer <token> on the HTTP upgrade request;
              401 before the handshake completes otherwise.
  Control     first JSON line carries "token": "<token>".
  MCP HTTP    Authorization: Bearer <token> (mcp/__init__.py).
"""
from __future__ import annotations

import atexit
import contextlib
import hmac
import os
import secrets
import stat
import sys
from pathlib import Path

TOKEN_ENV_FILE = "FREEFALL_TOKEN_FILE"  # explicit token file (tests, bench, odd setups)
STATE_ENV = "FREEFALL_STATE_DIR"  # override the private state directory


def state_dir() -> Path:
    """User-private directory for run-time files: created 0700, refused if it
    belongs to someone else or is open to group/other."""
    override = os.environ.get(STATE_ENV)
    if override:
        base = Path(override)
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "Freefall" / "run"
    else:
        xdg = os.environ.get("XDG_STATE_HOME")
        base = (Path(xdg) if xdg else Path.home() / ".local" / "state") / "freefall"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = base.stat()
    if info.st_uid != os.getuid():
        raise PermissionError(f"{base} is not owned by you")
    if info.st_mode & 0o077:
        os.chmod(base, 0o700)
    return base


def token_path(kind: str, port: int | str) -> Path:
    """kind: "brain" (WebSocket and control socket) or "mcp" (HTTP)."""
    explicit = os.environ.get(TOKEN_ENV_FILE)
    if explicit and kind == "brain":
        return Path(explicit)
    return state_dir() / f"{kind}-{port}.token"


def new_token() -> str:
    return secrets.token_urlsafe(32)


def write_token(path: Path, token: str) -> None:
    """Create `path` atomically with mode 0600 (never wider, even briefly)."""
    path = Path(path)
    with contextlib.suppress(FileNotFoundError):
        path.unlink()  # a stale file from a crashed run
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(fd, 0o600)  # umask can only remove bits, but be explicit
        os.write(fd, token.encode())
    finally:
        os.close(fd)


def read_token(path: Path) -> str:
    """Read a token file, refusing one that others could have read or written."""
    path = Path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError(f"{path} must be a regular file owned by you with mode 0600")
    return path.read_text().strip()


def read_brain_token(port: int | str) -> str | None:
    """The token of the brain on `port`, or None when no brain wrote one."""
    try:
        return read_token(token_path("brain", port))
    except FileNotFoundError:
        return None


def valid(presented: str | bytes | None, expected: str | None) -> bool:
    """Constant-time comparison. No expected token means nothing is valid."""
    if not presented or not expected:
        return False
    a = presented.encode() if isinstance(presented, str) else presented
    return hmac.compare_digest(a, expected.encode())


def bearer(header: str | None) -> str | None:
    """"Bearer abc" -> "abc"; anything else -> None."""
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


@contextlib.contextmanager
def issued(kind: str, port: int | str, token: str | None = None):
    """Make a fresh token, publish it in a 0600 file, yield it, delete the file
    on exit (normal exit, exception, or interpreter shutdown)."""
    path = token_path(kind, port)
    token = token or new_token()
    write_token(path, token)

    def remove():
        with contextlib.suppress(FileNotFoundError):
            # Only remove our own token: a newer run may have replaced the file.
            if path.read_text() == token:
                path.unlink()

    atexit.register(remove)
    try:
        yield token
    finally:
        remove()
        atexit.unregister(remove)
