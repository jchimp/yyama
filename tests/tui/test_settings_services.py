"""The real adapter of the Settings screen, on a temporary data folder."""

from datetime import UTC, datetime

import pytest

from yyama import __version__
from yyama.core.paths import Paths
from yyama.core.schemas import Install, Profile
from yyama.core.store import open_stores, write_profile
from yyama.tui.services.settings import RealSettings


def test_the_settings_snapshot_reads_the_choices_and_the_read_only_facts(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    install = Install(
        id="b1-cpu",
        tag="b1",
        backend="cpu",
        server_path="llama-server.exe",
        installed_at=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
    )
    open_stores(paths).installs.update(lambda file: file.model_copy(update={"installs": [install]}))
    write_profile(paths, Profile(name="fast", model="smol"))
    monkeypatch.setenv("YYAMA_HOME", str(paths.home))
    snapshot = RealSettings(paths.home).snapshot()
    assert [item.key for item in snapshot.settings][:2] == ["installs_dir", "models_dir"]
    assert snapshot.install_ids == ["b1-cpu"]
    assert snapshot.profile_names == ["fast"]
    assert snapshot.home == paths.home
    assert snapshot.home_env == str(paths.home)
    assert snapshot.version == __version__


def test_the_snapshot_has_no_home_variable_when_it_is_not_set(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("YYAMA_HOME")
    assert RealSettings(paths.home).snapshot().home_env is None
