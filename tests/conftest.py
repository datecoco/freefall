import pytest


@pytest.fixture(autouse=True)
def _private_files(tmp_path, monkeypatch):
    """Tests never read or write the real user's config or run-time files."""
    monkeypatch.setenv("FREEFALL_EXCLUDES_FILE", str(tmp_path / "excluded_apps.json"))
    monkeypatch.setenv("FREEFALL_STATE_DIR", str(tmp_path / "state"))
