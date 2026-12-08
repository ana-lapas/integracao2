import httpx
import pytest

from app.integrations.eskolare import (
    EskolareAPIError, EskolareAuthError, EskolareClient, EskolareError, EskolareSettings,
)

DEV = "https://api.eskolare-development.com/api/integrations/eskolare/"


def make_client(handler, **overrides) -> EskolareClient:
    settings = EskolareSettings(
        token="secret-token", env="development", max_retries=2, **overrides
    )
    return EskolareClient(
        settings, transport=httpx.MockTransport(handler), sleep=lambda _: None
    )


def test_sends_bearer_token_to_environment_domain():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"ok": True})

    make_client(handler).get("x/")
    assert seen["auth"] == "Bearer secret-token"
    assert seen["url"] == DEV + "x/"


def test_auth_error_is_not_retried():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(401, json={"detail": "invalid"})

    with pytest.raises(EskolareAuthError):
        make_client(handler).get("x/")
    assert calls["n"] == 1


def test_retries_transient_errors_then_succeeds():
    responses = iter([httpx.Response(503), httpx.Response(200, json={"ok": 1})])
    assert make_client(lambda r: next(responses)).get("x/") == {"ok": 1}


def test_gives_up_after_max_retries():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(503, text="down")

    with pytest.raises(EskolareAPIError) as exc:
        make_client(handler).get("x/")
    assert exc.value.status_code == 503
    assert calls["n"] == 3          # 1 tentativa + 2 retries


def test_paginate_follows_next():
    def handler(request):
        if "page=2" in str(request.url):
            return httpx.Response(200, json={"next": None, "results": [{"uid": "b"}]})
        return httpx.Response(
            200, json={"next": DEV + "x/?page=2", "results": [{"uid": "a"}]}
        )

    assert [r["uid"] for r in make_client(handler).paginate("x/")] == ["a", "b"]


def test_paginate_refuses_foreign_host():
    def handler(request):
        return httpx.Response(
            200, json={"next": "https://evil.example/x/?page=2", "results": []}
        )

    with pytest.raises(EskolareError):
        list(make_client(handler).paginate("x/"))


def test_token_is_not_exposed_in_settings_repr():
    assert "secret-token" not in repr(EskolareSettings(token="secret-token"))