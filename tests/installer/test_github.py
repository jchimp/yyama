import httpx
import pytest

from tests.installer.helpers import API, DOWNLOAD, FakeGitHub, tag_url
from tests.installer.real_asset_names import REAL_ASSET_NAMES, REAL_TAG
from yyama.core.errors import YyamaError
from yyama.core.http import USER_AGENT
from yyama.installer.github import fetch_release, resolve_release


def test_fetches_a_release_by_tag_and_ignores_fields_that_it_does_not_know(
    client: httpx.Client,
) -> None:
    release = fetch_release(client, REAL_TAG, env={})
    assert release.tag_name == REAL_TAG
    assert [asset.name for asset in release.assets] == list(REAL_ASSET_NAMES)


def test_follows_the_pointer_of_a_stable_release_to_the_build_release(
    client: httpx.Client, github: FakeGitHub
) -> None:
    resolved = resolve_release(client, env={})
    assert resolved.release.tag_name == REAL_TAG
    assert resolved.pointed_from == "v1.1.0"
    assert [request.url for request in github.requests] == [
        f"{API}/releases/latest",
        f"{DOWNLOAD}/v1.1.0/nightly-tag.txt",
        tag_url(REAL_TAG),
    ]


def test_a_build_release_is_used_as_it_is(client: httpx.Client) -> None:
    resolved = resolve_release(client, REAL_TAG, env={})
    assert resolved.pointed_from is None


def test_sends_the_token_to_the_api_host_only(client: httpx.Client, github: FakeGitHub) -> None:
    resolve_release(client, env={"GITHUB_TOKEN": " secret-token "})
    assert len(github.requests) == 3
    for request in github.requests:
        is_api = request.url.startswith("https://api.github.com/")
        assert request.authorization == ("Bearer secret-token" if is_api else None)
        assert request.user_agent == USER_AGENT


def test_sends_no_token_when_it_is_empty(client: httpx.Client, github: FakeGitHub) -> None:
    fetch_release(client, REAL_TAG, env={"GITHUB_TOKEN": "  "})
    assert github.requests[0].authorization is None


@pytest.mark.parametrize("tag", ["", "../x", "a b", "-x", "b1/../../c", "x" * 80])
def test_refuses_a_tag_that_is_not_plain(client: httpx.Client, tag: str) -> None:
    with pytest.raises(YyamaError, match="not a valid release tag"):
        fetch_release(client, tag, env={})


def test_says_that_a_release_was_not_found(client: httpx.Client) -> None:
    with pytest.raises(YyamaError, match="Release 'b1' was not found"):
        fetch_release(client, "b1", env={})


def test_explains_the_rate_limit_and_does_not_print_the_token(
    client: httpx.Client, github: FakeGitHub
) -> None:
    github.overrides[tag_url(REAL_TAG)] = lambda: httpx.Response(403, json={})
    with pytest.raises(YyamaError) as caught:
        fetch_release(client, REAL_TAG, env={"GITHUB_TOKEN": "secret-token"})
    assert "rate limit" in caught.value.message
    assert "GITHUB_TOKEN" in (caught.value.hint or "")
    assert "secret-token" not in str(caught.value)


def test_says_that_the_token_was_rejected(client: httpx.Client, github: FakeGitHub) -> None:
    github.overrides[tag_url(REAL_TAG)] = lambda: httpx.Response(401, json={})
    with pytest.raises(YyamaError, match="rejected the token"):
        fetch_release(client, REAL_TAG, env={"GITHUB_TOKEN": "secret-token"})


def test_refuses_data_with_an_unexpected_shape(client: httpx.Client, github: FakeGitHub) -> None:
    github.overrides[tag_url(REAL_TAG)] = lambda: httpx.Response(
        200, json={"tag_name": REAL_TAG, "assets": [{"name": 1}]}
    )
    with pytest.raises(YyamaError, match="unexpected shape"):
        fetch_release(client, REAL_TAG, env={})


def test_refuses_an_asset_with_a_download_url_that_is_not_https(
    client: httpx.Client, github: FakeGitHub
) -> None:
    asset = {"name": "a.zip", "size": 1, "browser_download_url": "http://example.com/a.zip"}
    github.overrides[tag_url(REAL_TAG)] = lambda: httpx.Response(
        200, json={"tag_name": REAL_TAG, "assets": [asset]}
    )
    with pytest.raises(YyamaError, match="unexpected shape"):
        fetch_release(client, REAL_TAG, env={})


def test_a_network_failure_is_a_message_for_the_user() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    with (
        httpx.Client(transport=httpx.MockTransport(refuse)) as client,
        pytest.raises(YyamaError, match="Could not reach GitHub"),
    ):
        fetch_release(client, REAL_TAG, env={})


def test_a_release_with_no_binaries_and_no_pointer_is_refused(
    client: httpx.Client, github: FakeGitHub
) -> None:
    github.overrides[tag_url("v2.0.0")] = lambda: httpx.Response(
        200, json={"tag_name": "v2.0.0", "assets": []}
    )
    with pytest.raises(YyamaError, match="has no prebuilt binaries"):
        resolve_release(client, "v2.0.0", env={})


def test_a_pointer_that_is_not_a_tag_is_refused(client: httpx.Client, github: FakeGitHub) -> None:
    github.overrides[f"{DOWNLOAD}/v1.1.0/nightly-tag.txt"] = lambda: httpx.Response(
        200, text="<html>not a tag</html>"
    )
    with pytest.raises(YyamaError, match="does not contain a release tag"):
        resolve_release(client, env={})
