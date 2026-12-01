"""The test archives must be the same bytes each time they are made."""

import time

import pytest

from tests.installer.helpers import default_files, make_archive


@pytest.mark.parametrize("name", ["a-bin-win-cpu-x64.zip", "a-bin-ubuntu-x64.tar.gz"])
def test_an_archive_does_not_depend_on_the_clock(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = make_archive(name, default_files(name))
    # One hour later: a time stamp from the clock would change the bytes.
    later = time.time() + 3600
    monkeypatch.setattr(time, "time", lambda: later)
    monkeypatch.setattr(time, "localtime", lambda *_: time.gmtime(later))
    assert make_archive(name, default_files(name)) == first
