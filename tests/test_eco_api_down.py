"""생태자연도 API 서버 장애(504·시간 초과) 시 재시도 없이 즉시 실패하고, 이후 호출은 바로 건너뛰는지."""
import io
import urllib.error

import pytest

from eia.analysis import eco


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setattr(eco, "_down", None)
    monkeypatch.setattr(eco, "_api", lambda: ("https://example.invalid/eco", "KEY"))
    yield


def _counting(monkeypatch, exc):
    calls = []

    def fake(url, timeout=None):
        calls.append(url)
        raise exc

    monkeypatch.setattr(eco.urllib.request, "urlopen", fake)
    return calls


def test_504_no_retry_and_hold(monkeypatch):
    calls = _counting(monkeypatch, urllib.error.HTTPError("u", 504, "Gateway Timeout", {}, io.BytesIO(b"")))
    with pytest.raises(eco.ApiDown):
        eco._request((0, 0, 1, 1), "1")
    assert len(calls) == 1
    with pytest.raises(eco.ApiDown):           # 이후 호출은 서버에 묻지 않음
        eco._request((0, 0, 1, 1), "2")
    assert len(calls) == 1


def test_timeout_no_retry(monkeypatch):
    calls = _counting(monkeypatch, TimeoutError("timed out"))
    with pytest.raises(eco.ApiDown):
        eco._request((0, 0, 1, 1), "1")
    assert len(calls) == 1


def test_urlerror_timeout(monkeypatch):
    calls = _counting(monkeypatch, urllib.error.URLError(TimeoutError("timed out")))
    with pytest.raises(eco.ApiDown):
        eco._request((0, 0, 1, 1), "1")
    assert len(calls) == 1


def test_other_error_retries_once(monkeypatch):
    calls = _counting(monkeypatch, ConnectionResetError("reset"))
    with pytest.raises(RuntimeError) as ei:
        eco._request((0, 0, 1, 1), "1")
    assert not isinstance(ei.value, eco.ApiDown)
    assert len(calls) == 2
    assert eco._down is None


def test_hold_expires(monkeypatch):
    monkeypatch.setattr(eco, "_down", (eco.time.monotonic() - eco.DOWN_HOLD - 1, "old"))
    eco._check_down()                          # 만료 → 예외 없음
