"""생태자연도: API 최우선. 서버 무응답(5xx·시간 초과·연결 실패)일 때만 ApiDown(→shp), API가 답한 오류는 그대로 알림."""
import io
import urllib.error

import pytest

from eia.analysis import eco


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setattr(eco, "_down", None)
    monkeypatch.setattr(eco, "_api", lambda: ("https://example.invalid/eco", "KEY"))
    monkeypatch.setattr(eco.time, "sleep", lambda s: None)
    yield


def _counting(monkeypatch, exc):
    calls = []

    def fake(url, timeout=None):
        calls.append(url)
        raise exc

    monkeypatch.setattr(eco.urllib.request, "urlopen", fake)
    return calls


def test_504_retry_once_then_hold(monkeypatch):
    calls = _counting(monkeypatch, urllib.error.HTTPError("u", 504, "Gateway Timeout", {}, io.BytesIO(b"")))
    with pytest.raises(eco.ApiDown):
        eco._request((0, 0, 1, 1), "1")
    assert len(calls) == 2                     # 한 번 더 물어본 뒤 무응답 판정
    with pytest.raises(eco.ApiDown):           # 이후 호출은 서버에 묻지 않음
        eco._request((0, 0, 1, 1), "2")
    assert len(calls) == 2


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


def test_connection_error_retries_once_then_down(monkeypatch):
    calls = _counting(monkeypatch, ConnectionResetError("reset"))
    with pytest.raises(eco.ApiDown):
        eco._request((0, 0, 1, 1), "1")
    assert len(calls) == 2


def test_http_4xx_is_not_fallback(monkeypatch):
    calls = _counting(monkeypatch, urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b"")))
    with pytest.raises(RuntimeError) as ei:
        eco._request((0, 0, 1, 1), "1")
    assert not isinstance(ei.value, eco.ApiDown)   # 서버가 답했으므로 shp로 몰래 바꾸지 않음
    assert len(calls) == 1 and eco._down is None


def test_missing_key_falls_back(monkeypatch):
    def nokey():
        raise RuntimeError("키 파일 없음")
    monkeypatch.setattr(eco, "_api", nokey)
    with pytest.raises(eco.ApiDown):
        eco._request((0, 0, 1, 1), "1")


def test_api_error_does_not_use_shp(monkeypatch):
    monkeypatch.setattr(eco, "api_grades", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("생태자연도 API 오류: x")))
    monkeypatch.setattr(eco, "_shp_grades", lambda *a, **k: pytest.fail("shp를 쓰면 안 됨"))
    from shapely.geometry import box
    with pytest.raises(RuntimeError):
        eco.load_grades(box(0, 0, 10, 10), 100)


def test_application_error_is_server_down(monkeypatch):
    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'<ows:ExceptionReport><ows:Exception><ows:ExceptionText>APPLICATION_ERROR</ows:ExceptionText>'
    calls = []
    monkeypatch.setattr(eco.urllib.request, "urlopen", lambda url, timeout=None: calls.append(url) or R())
    with pytest.raises(eco.ApiDown):
        eco._request((0, 0, 1, 1), "1")
    assert len(calls) == 2
