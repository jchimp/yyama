"""Tests of the real client with the library functions replaced. No network.

The proof against the real Hub (progress during the transfer, cancel, resume) is a manual run:
see the description of the pull request.
"""

import hashlib
import threading
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

import httpx2
import pytest
from huggingface_hub import HfApi
from huggingface_hub.errors import GatedRepoError, HfHubHTTPError, RepositoryNotFoundError
from huggingface_hub.file_download import HfFileMetadata
from huggingface_hub.hf_api import ModelInfo, RepoFolder
from huggingface_hub.hf_api import RepoFile as HubRepoFile
from tqdm import tqdm

from yyama.core.errors import YyamaError
from yyama.hf import client as client_module
from yyama.hf.client import HfHubClient, read_token
from yyama.hf.model import DownloadResult, PullCancelledError, RepoFile
from yyama.hf.partial import find_partials, partial_path

URL_HOST = "https://huggingface.co"
CDN = "https://cdn-lfs.example.com/signed/abc"
CONTENT = bytes(range(256)) * 40  # 10240 bytes
SHA = hashlib.sha256(CONTENT).hexdigest()
CHUNK = 1024


class FakeLibrary:
    """Replaces `get_hf_file_metadata` and `http_get` in the client module."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.etag = "etag-one"
        self.location = CDN
        self.size: int | None = len(CONTENT)
        self.content = CONTENT
        self.resume_sizes: list[int] = []
        self.headers: list[dict[str, str]] = []
        self.urls: list[str] = []
        self.stop_after: int | None = None
        """Raise a network-like stop after this many bytes, as a cut connection would."""
        monkeypatch.setattr(client_module, "get_hf_file_metadata", self.metadata)
        monkeypatch.setattr(client_module, "http_get", self.http_get)

    def metadata(self, url: str, **_: object) -> HfFileMetadata:
        return HfFileMetadata(
            commit_hash="c0ffee",
            etag=self.etag,
            location=self.location,
            size=self.size,
            xet_file_data=None,
        )

    def http_get(
        self,
        url: str,
        temp_file: BinaryIO,
        *,
        resume_size: int = 0,
        headers: dict[str, str] | None = None,
        expected_size: int | None = None,
        displayed_filename: str | None = None,
        tqdm_class: type[tqdm] | None = None,
    ) -> None:
        assert tqdm_class is not None
        self.urls.append(url)
        self.resume_sizes.append(resume_size)
        self.headers.append(dict(headers or {}))
        bar = tqdm_class(total=expected_size, initial=resume_size, desc=displayed_filename)
        position = resume_size
        while position < len(self.content):
            chunk = self.content[position : position + CHUNK]
            bar.update(len(chunk))
            temp_file.write(chunk)
            position += len(chunk)
            if self.stop_after is not None and position >= self.stop_after:
                raise ConnectionError("cut")


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> FakeLibrary:
    return FakeLibrary(monkeypatch)


def _file(sha: str | None = SHA) -> RepoFile:
    return RepoFile("m/Model-Q4_0.gguf", len(CONTENT), sha)


def _download(
    destination: Path,
    *,
    token: str | None = None,
    cancel: threading.Event | None = None,
    progress: list[tuple[int, int]] | None = None,
    file: RepoFile | None = None,
) -> DownloadResult:
    sink = progress if progress is not None else []
    return HfHubClient(token).download_file(
        "user/repo",
        file or _file(),
        destination,
        on_progress=lambda done, total: sink.append((done, total)),
        cancel=cancel or threading.Event(),
    )


def test_download_writes_the_file_and_reports_during_the_transfer(
    library: FakeLibrary, tmp_path: Path
) -> None:
    destination = tmp_path / "user" / "repo" / "m" / "Model-Q4_0.gguf"
    progress: list[tuple[int, int]] = []

    result = _download(destination, progress=progress)

    assert destination.read_bytes() == CONTENT
    assert result.downloaded_bytes == len(CONTENT)
    assert result.resumed_bytes == 0
    assert find_partials(destination) == []
    # One report per chunk, not one at the end.
    assert len(progress) > len(CONTENT) // CHUNK
    assert progress[0] == (0, len(CONTENT))
    assert progress[-1] == (len(CONTENT), len(CONTENT))
    assert [done for done, _ in progress] == sorted(done for done, _ in progress)
    assert library.urls == [CDN]


def test_the_token_goes_to_the_hub_host_only_not_to_the_cdn(
    library: FakeLibrary, tmp_path: Path
) -> None:
    _download(tmp_path / "a.gguf", token="hf_secret")
    library.location = f"{URL_HOST}/user/repo/resolve/main/m/Model-Q4_0.gguf"
    _download(tmp_path / "b.gguf", token="hf_secret")

    first, second = library.headers
    assert not any(key.lower() == "authorization" for key in first)
    assert second["authorization"] == "Bearer hf_secret"
    assert first["user-agent"].startswith("yyama/")


def test_no_token_is_sent_when_none_is_given(library: FakeLibrary, tmp_path: Path) -> None:
    library.location = f"{URL_HOST}/x"

    _download(tmp_path / "a.gguf")

    assert not any(key.lower() == "authorization" for key in library.headers[0])


def test_cancel_keeps_the_partial_file_and_the_next_call_resumes(
    library: FakeLibrary, tmp_path: Path
) -> None:
    destination = tmp_path / "f.gguf"
    cancel = threading.Event()
    progress: list[tuple[int, int]] = []

    def stop_at_half(done: int, total: int) -> None:
        progress.append((done, total))
        if done >= len(CONTENT) // 2:
            cancel.set()

    with pytest.raises(PullCancelledError):
        HfHubClient().download_file(
            "user/repo", _file(), destination, on_progress=stop_at_half, cancel=cancel
        )

    [partial] = find_partials(destination)
    assert not destination.exists()
    # The chunk that raised was not written, so the partial file is a clean prefix.
    assert CONTENT.startswith(partial.read_bytes())
    kept = partial.stat().st_size
    assert len(CONTENT) // 2 - CHUNK <= kept < len(CONTENT)

    result = _download(destination)

    assert library.resume_sizes == [0, kept]
    assert result.resumed_bytes == kept
    assert result.downloaded_bytes == len(CONTENT) - kept
    assert destination.read_bytes() == CONTENT
    assert find_partials(destination) == []


def test_a_cut_connection_keeps_the_partial_file(library: FakeLibrary, tmp_path: Path) -> None:
    destination = tmp_path / "f.gguf"
    library.stop_after = 3 * CHUNK

    with pytest.raises(YyamaError, match="Cannot reach Hugging Face"):
        _download(destination)

    assert find_partials(destination)[0].stat().st_size == 3 * CHUNK


def test_a_partial_file_of_another_upload_is_discarded(
    library: FakeLibrary, tmp_path: Path
) -> None:
    destination = tmp_path / "f.gguf"
    stale = partial_path(destination, "old-etag")
    stale.write_bytes(b"x" * 500)

    result = _download(destination)

    assert not stale.exists()
    assert library.resume_sizes == [0]
    assert result.resumed_bytes == 0


def test_a_partial_file_longer_than_the_file_is_discarded(
    library: FakeLibrary, tmp_path: Path
) -> None:
    destination = tmp_path / "f.gguf"
    partial_path(destination, library.etag).write_bytes(b"x" * (len(CONTENT) + 1))

    _download(destination)

    assert library.resume_sizes == [0]
    assert destination.read_bytes() == CONTENT


def test_a_resumed_file_with_a_wrong_checksum_is_deleted(
    library: FakeLibrary, tmp_path: Path
) -> None:
    destination = tmp_path / "f.gguf"
    # A first part that the server would not have sent: the stitched file is damaged.
    partial_path(destination, library.etag).write_bytes(b"\xff" * 1000)

    with pytest.raises(YyamaError, match="checksum"):
        _download(destination)

    assert not destination.exists()
    assert find_partials(destination) == []


def test_a_fresh_file_with_a_wrong_checksum_is_deleted(
    library: FakeLibrary, tmp_path: Path
) -> None:
    destination = tmp_path / "f.gguf"
    # The right size and the wrong bytes: only the checksum can see it.
    library.content = b"\x01" * len(CONTENT)

    with pytest.raises(YyamaError, match="checksum"):
        _download(destination)

    assert not destination.exists()
    assert find_partials(destination) == []


def test_a_file_without_a_digest_is_checked_by_size_only(
    library: FakeLibrary, tmp_path: Path
) -> None:
    library.content = b"\x01" * len(CONTENT)

    _download(tmp_path / "f.gguf", file=_file(sha=None))

    assert (tmp_path / "f.gguf").read_bytes() == library.content


def test_a_short_download_without_an_error_is_a_failure_that_keeps_the_partial(
    library: FakeLibrary, tmp_path: Path
) -> None:
    library.content = CONTENT[:2000]

    with pytest.raises(YyamaError, match="ended with 2000 of 10240 bytes"):
        _download(tmp_path / "f.gguf")

    assert len(find_partials(tmp_path / "f.gguf")) == 1


def test_a_cancel_set_before_the_call_does_nothing(library: FakeLibrary, tmp_path: Path) -> None:
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(PullCancelledError):
        _download(tmp_path / "f.gguf", cancel=cancel)

    assert library.urls == []


def test_partial_names_hold_the_etag_and_are_found_again(tmp_path: Path) -> None:
    destination = tmp_path / "m.gguf"
    one = partial_path(destination, '"abc/../def"')
    other = tmp_path / "m.gguf.other"
    one.write_bytes(b"1")
    other.write_bytes(b"2")

    assert one.name == "m.gguf.abcdef.incomplete"
    assert find_partials(destination) == [one]
    assert find_partials(tmp_path / "missing" / "m.gguf") == []


@pytest.mark.parametrize(
    ("env", "token"),
    [({}, None), ({"HF_TOKEN": ""}, None), ({"HF_TOKEN": "  "}, None), ({"HF_TOKEN": " t "}, "t")],
)
def test_read_token_comes_from_the_environment_only(env: dict[str, str], token: str | None) -> None:
    assert read_token(env) == token


def test_read_token_reads_the_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_TOKEN", "from-env")

    assert read_token() == "from-env"


def _response(status: int) -> httpx2.Response:
    return httpx2.Response(status, request=httpx2.Request("GET", f"{URL_HOST}/api/x"))


def _raises(error: Exception) -> Callable[..., None]:
    def fail(*_: object, **__: object) -> None:
        raise error

    return fail


def test_a_missing_repository_names_the_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        HfApi, "list_repo_tree", _raises(RepositoryNotFoundError("x", response=_response(404)))
    )

    with pytest.raises(YyamaError) as error:
        HfHubClient().list_files("user/gone")

    assert "HTTP 404" in error.value.message
    assert "Check the name 'user/gone'" in str(error.value.hint)


@pytest.mark.parametrize("token", [None, "hf_secret"])
def test_a_refused_repository_explains_gating_and_never_prints_the_token(
    monkeypatch: pytest.MonkeyPatch, token: str | None
) -> None:
    monkeypatch.setattr(
        HfApi, "list_repo_tree", _raises(GatedRepoError("x", response=_response(403)))
    )

    with pytest.raises(YyamaError) as error:
        HfHubClient(token).list_files("user/gated")

    text = str(error.value)
    assert "HTTP 403" in text
    assert "HF_TOKEN" in text
    assert "settings/tokens" in text
    assert ("is not set" in text) == (token is None)
    assert "hf_secret" not in text


def test_a_rate_limit_and_a_server_error_get_their_own_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        HfApi, "list_repo_tree", _raises(HfHubHTTPError("x", response=_response(429)))
    )
    with pytest.raises(YyamaError, match="rate limit"):
        HfHubClient().list_files("user/repo")

    monkeypatch.setattr(
        HfApi, "list_repo_tree", _raises(HfHubHTTPError("x", response=_response(500)))
    )
    with pytest.raises(YyamaError, match="failed with HTTP 500"):
        HfHubClient().list_files("user/repo")


def test_a_network_failure_is_reported_for_the_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(HfApi, "list_models", _raises(httpx2.ConnectError("no route")))

    with pytest.raises(YyamaError, match="Cannot reach Hugging Face"):
        HfHubClient().search("smol", 5)


def test_a_bug_is_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(HfApi, "list_models", _raises(KeyError("bug")))

    with pytest.raises(KeyError):
        HfHubClient().search("smol", 5)


def test_list_files_reads_sizes_and_only_real_digests(monkeypatch: pytest.MonkeyPatch) -> None:
    lfs = {"oid": "a" * 64, "size": 5000, "pointerSize": 130}
    gated = {"oid": "*" * 64, "size": 7000, "pointerSize": 130}

    def tree(*_: object, **__: object) -> Iterable[HubRepoFile | RepoFolder]:
        return [
            RepoFolder(path="sub", oid="t"),
            HubRepoFile(path="sub/a.gguf", size=130, oid="b", lfs=lfs),
            HubRepoFile(path="b.gguf", size=7, oid="b", lfs=gated),
            HubRepoFile(path="README.md", size=99, oid="b"),
        ]

    monkeypatch.setattr(HfApi, "list_repo_tree", tree)

    files = HfHubClient().list_files("user/repo")

    assert files == [
        RepoFile("sub/a.gguf", 5000, "a" * 64),
        RepoFile("b.gguf", 7000, None),
        RepoFile("README.md", 99, None),
    ]


def test_search_asks_for_gguf_most_downloaded_and_maps_the_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    def list_models(self: HfApi, **kwargs: object) -> Iterable[ModelInfo]:
        seen.update(kwargs)
        return [
            ModelInfo(
                id="user/a-GGUF",
                downloads=10,
                likes=2,
                gated="manual",
                private=False,
                last_modified="2026-01-02T00:00:00.000Z",
            ),
            ModelInfo(id="user/b-GGUF", gated=False),
        ]

    monkeypatch.setattr(HfApi, "list_models", list_models)

    hits = HfHubClient("tok").search("smol", 5)

    assert seen["search"] == "smol"
    assert seen["filter"] == "gguf"
    assert seen["sort"] == "downloads"
    assert seen["limit"] == 5
    assert seen["token"] == "tok"
    assert [(h.repo, h.downloads, h.likes, h.gated) for h in hits] == [
        ("user/a-GGUF", 10, 2, True),
        ("user/b-GGUF", 0, 0, False),
    ]
    assert hits[0].last_modified == datetime(2026, 1, 2, tzinfo=UTC)
    assert hits[1].last_modified is None


def test_the_library_stored_token_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def list_models(self: HfApi, **kwargs: object) -> Iterable[ModelInfo]:
        seen.update(kwargs)
        return []

    monkeypatch.setattr(HfApi, "list_models", list_models)

    HfHubClient().search("smol", 5)

    # `False` turns off the lookup of `~/.cache/huggingface/token`; `None` would not.
    assert seen["token"] is False


def test_search_refuses_a_limit_out_of_range() -> None:
    for limit in (0, 101):
        with pytest.raises(YyamaError, match="from 1 to 100"):
            HfHubClient().search("x", limit)
