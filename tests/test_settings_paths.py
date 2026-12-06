from pathlib import Path

import pytest

from nexus_play.core.settings import DEFAULTS, SettingsService
from nexus_play.paths import AppPaths, default_root


def test_defaults(context):
    for key, value in DEFAULTS.items():
        assert context.settings.get(key) == value


def test_set_persists_and_notifies(database):
    settings = SettingsService(database)
    seen = []
    settings.subscribe(lambda k, v: seen.append((k, v)))
    settings.set("ui.animations", False)
    assert seen == [("ui.animations", False)]
    assert SettingsService(database).get("ui.animations") is False


def test_unknown_key_and_wrong_type(context):
    with pytest.raises(KeyError):
        context.settings.get("nao.existe")
    with pytest.raises(TypeError):
        context.settings.set("ui.animations", "sim")


def test_corrupted_value_falls_back_to_default(database):
    database.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES ('ui.animations', '{quebrado', 'now')"
    )
    assert SettingsService(database).get("ui.animations") is True


def test_paths_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXUS_PLAY_HOME", str(tmp_path / "x"))
    assert default_root() == tmp_path / "x"


def _fake_profile(monkeypatch, tmp_path):
    monkeypatch.delenv("NEXUS_PLAY_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    return tmp_path / "Local" / "Nexus Play", tmp_path / "Roaming" / "NexusPlay"


def test_paths_new_install_uses_localappdata(monkeypatch, tmp_path):
    current, legacy = _fake_profile(monkeypatch, tmp_path)
    assert default_root() == current
    assert not current.exists() and not legacy.exists()          # só resolve, não cria nada


def test_paths_keep_legacy_data_where_it_is(monkeypatch, tmp_path):
    current, legacy = _fake_profile(monkeypatch, tmp_path)
    legacy.mkdir(parents=True)
    (legacy / "nexus.db").write_bytes(b"dados")
    assert default_root() == legacy                              # dados antigos continuam no lugar
    assert (legacy / "nexus.db").read_bytes() == b"dados" and not current.exists()
    # Se o local novo já tem um banco, ele é o usado.
    current.mkdir(parents=True)
    (current / "nexus.db").write_bytes(b"novo")
    assert default_root() == current


def test_paths_ensure_creates_folders(tmp_path):
    paths = AppPaths(tmp_path / "r").ensure()
    for folder in (paths.backups, paths.covers, paths.backgrounds, paths.icons, paths.thumbs, paths.logs):
        assert folder.is_dir()
    assert paths.database == tmp_path / "r" / "nexus.db"
