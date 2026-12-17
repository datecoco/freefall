"""Default capture exclusions: password managers, wallets, banking."""
import json

import pytest

from freefall import excludes
from freefall.cli import _config_from_args, build_parser, exclusion_summary
from freefall.config import Config, load_config


def test_file_is_created_on_first_run_with_the_defaults(tmp_path):
    path = tmp_path / "excluded_apps.json"
    assert not path.exists()
    cfg = load_config()
    data = json.loads(path.read_text())
    assert data["version"] == 1 and data["apps"] == list(excludes.DEFAULT_EXCLUDES)
    assert cfg.excluded_apps() == list(excludes.DEFAULT_EXCLUDES)


def test_existing_file_is_never_overwritten(tmp_path):
    path = tmp_path / "excluded_apps.json"
    path.write_text(json.dumps({"version": 1, "apps": ["com.mine.*"]}))
    load_config()
    assert json.loads(path.read_text())["apps"] == ["com.mine.*"]
    assert Config().excluded_apps() == ["com.mine.*"]


@pytest.mark.parametrize("bundle,name", [
    ("com.1password.1password", "1Password"),
    ("com.agilebits.onepassword7", "1Password 7"),
    ("com.agilebits.onepassword-osx-helper", ""),
    ("", "1Password mini"),
    ("com.apple.keychainaccess", "Keychain Access"),
    ("com.apple.Passwords", "Passwords"),
    ("com.bitwarden.desktop", "Bitwarden"),
    ("", "Dashlane"), ("", "LastPass"), ("org.keepassxc.keepassxc", "KeePassXC"),
    ("", "Exodus"), ("", "Ledger Live"), ("", "Trezor Suite"), ("", "Coinbase Wallet"),
    ("", "Electrum"), ("", "Atomic Wallet"), ("", "Trust Wallet"), ("", "Phantom"), ("", "Binance"),
    ("", "Chase"), ("", "Bank of America"),
])
def test_defaults_cover_the_required_apps(bundle, name):
    assert excludes.is_excluded(excludes.DEFAULT_EXCLUDES, bundle, name), (bundle, name)


@pytest.mark.parametrize("bundle,name", [
    ("com.apple.finder", "Finder"), ("com.apple.Safari", "Safari"), ("com.apple.Terminal", "Terminal"),
    ("com.microsoft.VSCode", "Visual Studio Code"), ("com.apple.systempreferences", "System Settings"),
])
def test_ordinary_apps_are_not_excluded(bundle, name):
    assert not excludes.is_excluded(excludes.DEFAULT_EXCLUDES, bundle, name)


def test_matching_is_case_insensitive_and_anchored():
    assert excludes.matches("1password*", "", "1PASSWORD mini")
    assert not excludes.matches("Chase", "", "Purchase")  # whole name, not a substring
    assert not excludes.matches("", "x", "x")


def test_corrupt_file_falls_back_to_defaults_not_to_nothing(tmp_path):
    (tmp_path / "excluded_apps.json").write_text("{not json")
    assert excludes.load() == list(excludes.DEFAULT_EXCLUDES)


def parse(*argv):
    return _config_from_args(build_parser().parse_args(["doctor", *argv]))


def test_exclude_app_adds():
    cfg = parse("--exclude-app", "com.acme.vault", "--exclude-app", "Acme*")
    apps = cfg.excluded_apps()
    assert "com.acme.vault" in apps and "Acme*" in apps and "Exodus" in apps


def test_include_app_removes_exact_and_pattern_matches():
    cfg = parse("--include-app", "Exodus")
    assert not excludes.is_excluded(cfg.excluded_apps(), "", "Exodus")
    cfg = parse("--include-app", "com.agilebits.onepassword7")  # removes the glob that covers it
    assert not excludes.is_excluded(cfg.excluded_apps(), "com.agilebits.onepassword7", "")
    assert excludes.is_excluded(cfg.excluded_apps(), "com.bitwarden.desktop", "")


def test_no_default_excludes_keeps_only_your_own_entries(tmp_path):
    (tmp_path / "excluded_apps.json").write_text(json.dumps({"apps": [*excludes.DEFAULT_EXCLUDES, "com.mine.secret"]}))
    cfg = parse("--no-default-excludes", "--exclude-app", "Extra")
    assert cfg.excluded_apps() == ["com.mine.secret", "Extra"]
    assert not excludes.is_excluded(cfg.excluded_apps(), "com.1password.1password", "1Password")


def test_env_and_toml_can_turn_defaults_off(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEFALL_DEFAULT_EXCLUDES", "0")
    assert load_config().excluded_apps() == []
    monkeypatch.delenv("FREEFALL_DEFAULT_EXCLUDES")
    toml = tmp_path / "c.toml"
    toml.write_text('exclude_bundle_ids = ["a.b"]\ninclude_apps = ["Exodus"]\n')
    apps = load_config(toml).excluded_apps()
    assert "a.b" in apps and "Exodus" not in apps


def test_dry_run_stays_the_default():
    assert Config().dry_run is True
    assert build_parser().parse_args(["run", "--text", "x"]).live is False


def test_sck_filter_hides_matching_apps(monkeypatch):
    """The ScreenCaptureKit backend picks apps by glob on bundle id or name."""
    pytest.importorskip("freefall.capture.backends")
    from freefall.capture import backends

    class App:
        def __init__(self, b, n):
            self.b, self.n = b, n

        def bundleIdentifier(self):
            return self.b

        def applicationName(self):
            return self.n

    seen = {}

    class Filter:
        @classmethod
        def alloc(cls):
            return cls()

        def initWithDisplay_excludingApplications_exceptingWindows_(self, d, apps, w):
            seen["apps"] = [a.n for a in apps]
            return self

    class Content:
        def displays(self):
            return [type("D", (), {"displayID": lambda s: 1})()]

        def applications(self):
            return [App("com.1password.1password", "1Password"), App("com.apple.Safari", "Safari"),
                    App("x.y", "Exodus")]

    import sys, types
    sck = types.SimpleNamespace(SCContentFilter=Filter)
    monkeypatch.setitem(sys.modules, "ScreenCaptureKit", sck)
    b = backends.SCKBackend.__new__(backends.SCKBackend)
    b.exclude, b._filter, b._filter_display, b._filter_at = list(excludes.DEFAULT_EXCLUDES), None, None, 0.0
    b._content = lambda: Content()
    b._get_filter(types.SimpleNamespace(display_id=1))
    assert seen["apps"] == ["1Password", "Exodus"]


def test_mss_fallback_refuses_when_apps_must_be_hidden(monkeypatch):
    from freefall.capture import backends

    monkeypatch.setattr(backends, "SCKBackend", lambda *_: (_ for _ in ()).throw(RuntimeError("no sck")))
    with pytest.raises(backends.CaptureError, match="cannot hide excluded apps"):
        backends.make_backend("auto", ["Exodus"])


def test_summary_reports_state():
    assert "defaults on" in exclusion_summary(Config())
    cfg = Config()
    cfg.default_excludes = False
    assert "OFF" in exclusion_summary(cfg)


def test_swift_defaults_match_python_defaults():
    """app/Sources/FreefallCore/ExcludedApps.swift keeps its own copy of the list."""
    import re
    from pathlib import Path

    src = (Path(__file__).parent.parent / "app/Sources/FreefallCore/ExcludedApps.swift").read_text()
    block = src.split("public static let defaults: [String] = [", 1)[1].split("\n    ]", 1)[0]
    block = re.sub(r"//[^\n]*", "", block)
    assert re.findall(r'"([^"]+)"', block) == list(excludes.DEFAULT_EXCLUDES)
