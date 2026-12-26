import re

import httpx
import pytest

from yyama import __version__
from yyama.core.http import USER_AGENT, create_client


class TestHttp:
    def test_user_agent_is_generic(self) -> None:
        assert f"yyama/{__version__}" == USER_AGENT
        assert re.fullmatch(r"yyama/[0-9A-Za-z.+-]+", USER_AGENT)

    def test_client_sends_the_user_agent_and_extra_headers(self) -> None:
        seen: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={"ok": True})

        transport = httpx.MockTransport(handle)
        with create_client(
            transport=transport, headers={"Accept": "application/json"}, base_url="https://x.test"
        ) as client:
            response = client.get("/api")
        assert response.json() == {"ok": True}
        assert seen[0].url == "https://x.test/api"
        assert seen[0].headers["User-Agent"] == USER_AGENT
        assert seen[0].headers["Accept"] == "application/json"

    def test_client_uses_the_environment_unless_told_not_to(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HTTP_PROXY", "http://proxy.test:3128")
        with create_client() as with_env, create_client(trust_env=False) as without_env:
            assert with_env.trust_env
            assert not without_env.trust_env
