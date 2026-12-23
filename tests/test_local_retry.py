"""The local server can crash mid-request (GPU driver reset) and come back; that is retried, not scored."""
import httpx
import pytest

from clerk.brains import local

OK = {"message": {"content": "hi"}}


def _fake_post(monkeypatch, outcomes):
    calls = []

    def post(url, json=None, timeout=None):
        calls.append(url)
        o = outcomes[len(calls) - 1]
        if isinstance(o, Exception):
            raise o
        return httpx.Response(o, json=OK if o == 200 else {"error": "x"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(local.httpx, "post", post)
    monkeypatch.setattr(local.time, "sleep", lambda s: None)
    return calls


def test_server_error_is_retried(monkeypatch):
    calls = _fake_post(monkeypatch, [500, 200])
    assert local._chat({}, "http://x", 1) == OK
    assert len(calls) == 2


def test_gives_up_after_three_attempts(monkeypatch):
    calls = _fake_post(monkeypatch, [500, 500, 500])
    with pytest.raises(httpx.HTTPStatusError):
        local._chat({}, "http://x", 1)
    assert len(calls) == 3


def test_client_error_is_not_retried(monkeypatch):
    calls = _fake_post(monkeypatch, [404])
    with pytest.raises(httpx.HTTPStatusError):
        local._chat({}, "http://x", 1)
    assert len(calls) == 1
