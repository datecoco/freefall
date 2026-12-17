"""Apps that are never captured: password managers, wallets, banking.

The list lives in a user-editable JSON file, created with the defaults below on
first run:

    macOS  ~/Library/Application Support/Freefall/excluded_apps.json
    other  $XDG_CONFIG_HOME/freefall/excluded_apps.json (~/.config/freefall/...)
    (override the path with FREEFALL_EXCLUDES_FILE)

    {"version": 1, "apps": ["com.1password.1password", "Exodus", ...]}

An entry is a case-insensitive glob (`*`, `?`) matched against an app's bundle
id OR its display name, so "com.agilebits.onepassword*" and "1Password mini"
both work. The Swift app reads the same file (FreefallCore/ExcludedApps.swift).

Per run, on top of the file:
  --exclude-app X       add X
  --include-app X       remove X (and any entry whose pattern matches X)
  --no-default-excludes ignore the built-in defaults (entries you added to the
                        file yourself still apply)

The defaults are best-effort: names are reliable, some bundle ids were written
from memory and may not match every release. Add your own entries for anything
sensitive you run, and check what is excluded with `freefall doctor`.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
from fnmatch import fnmatchcase
from pathlib import Path

FILE_ENV = "FREEFALL_EXCLUDES_FILE"

DEFAULT_EXCLUDES: tuple[str, ...] = (
    # Password managers
    "com.1password.*",  # 1Password 8 and its helpers
    "com.agilebits.onepassword*",  # 1Password 4 to 7, mini, helpers
    "1Password*",  # by name: "1Password", "1Password 7", "1Password mini"
    "com.apple.keychainaccess",
    "Keychain Access",
    "com.apple.Passwords*",  # the macOS Passwords app
    "Passwords",
    "com.bitwarden.*",
    "Bitwarden",
    "com.dashlane.*",
    "Dashlane",
    "com.lastpass.*",
    "LastPass",
    "org.keepassxc.*",
    "KeePassXC",
    # Crypto wallets (desktop apps; browser extensions such as MetaMask are not apps)
    "Exodus",
    "com.exodus.*",
    "Ledger Live",
    "com.ledger.*",
    "Trezor Suite",
    "io.trezor.*",
    "Coinbase*",
    "com.coinbase.*",
    "Electrum*",
    "org.electrum.*",
    "Atomic Wallet",
    "Trust Wallet",
    "Phantom*",
    "app.phantom.*",
    "Binance*",
    "com.binance.*",
    # Banking and payments, by name (edit this to match your own banks)
    "Chase",
    "Bank of America",
    "Wells Fargo",
    "Capital One",
    "Citi*",
    "Revolut",
    "PayPal",
    "Venmo",
)


def file_path() -> Path:
    override = os.environ.get(FILE_ENV)
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Freefall" / "excluded_apps.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "freefall" / "excluded_apps.json"


def save(entries: list[str], path: Path | None = None) -> Path:
    path = Path(path or file_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"version": 1, "apps": list(entries)}, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)
    return path


def ensure_file(path: Path | None = None) -> Path:
    """Create the file with the defaults on first run. Never overwrites."""
    path = Path(path or file_path())
    if not path.exists():
        with contextlib.suppress(OSError):  # read-only home: defaults still apply in memory
            save(list(DEFAULT_EXCLUDES), path)
    return path


def load(path: Path | None = None) -> list[str]:
    """The entries in the file. A missing or unreadable file means the
    defaults (fail closed: never an empty list because of a typo)."""
    path = Path(path or file_path())
    try:
        data = json.loads(path.read_text())
        apps = data["apps"] if isinstance(data, dict) else data
        if not isinstance(apps, list) or not all(isinstance(a, str) for a in apps):
            raise ValueError
        return [a.strip() for a in apps if a.strip()]
    except (OSError, ValueError, KeyError):
        return list(DEFAULT_EXCLUDES)


def matches(entry: str, bundle_id: str = "", name: str = "") -> bool:
    e = entry.strip().lower()
    return bool(e) and any(v and fnmatchcase(v.lower(), e) for v in (bundle_id, name))


def is_excluded(entries, bundle_id: str = "", name: str = "") -> bool:
    return any(matches(e, bundle_id, name) for e in entries)


def effective(
    *, extra=(), remove=(), use_defaults: bool = True, path: Path | None = None
) -> list[str]:
    """The list for one run: file entries (minus built-in defaults when
    `use_defaults` is False) plus `extra`, minus anything `remove` names."""
    entries = load(path)
    if not use_defaults:
        defaults = {d.lower() for d in DEFAULT_EXCLUDES}
        entries = [e for e in entries if e.lower() not in defaults]
    out: list[str] = []
    for e in [*entries, *extra]:
        e = e.strip()
        if e and e.lower() not in {o.lower() for o in out}:
            out.append(e)
    for r in remove:
        out = [e for e in out if e.lower() != r.strip().lower() and not matches(e, r, r)]
    return out
