"""산줄기 분류값(신산경도 '대분류')과 육상태양광 능선 이격 기준."""
import pytest

from eia.analysis import ridge
from eia.rules.engine import make_content

AVOID_LABEL = "백두대간 및 정맥 보호지역"
INFO = {"project_type": "solar", "address": "가상시 가상면 가상리 1", "area_m2": 10000}


def item(cls, dist, cross=0, name=None):
    return {"name": name or f"가상{cls}", "cls": cls, "dist_m": dist, "cross_m": cross}


def analysis(*items):
    """이전 버전이 저장하던 형태: 원본 분류값 그대로, nearest 에는 백두대간·기맥이 빠져 있음."""
    near = {c: next((e for e in items if e["cls"] == c), None) for c in ("백두대간", "정맥", "지맥")}
    return {"ridge": {"items": list(items), "nearest": near,
                      "crossing": [e for e in items if e["cross_m"]]}}


def avoid_value(a):
    rows = make_content(INFO, a)["solar_avoid"]
    return next(r["value"] for r in rows if r["label"] == AVOID_LABEL)


@pytest.mark.parametrize("raw, expected", [("대간", "백두대간"), (" 대간 ", "백두대간"), ("백두대간", "백두대간"),
                                           ("정맥", "정맥"), ("기맥", "기맥"), ("지맥", "지맥")])
def test_norm_cls(raw, expected):
    assert ridge.norm_cls(raw) == expected


@pytest.mark.parametrize("cls, limit", [("대간", 100), ("정맥", 100), ("기맥", 100), ("지맥", 50)])
def test_solar_avoid_buffer_boundary(cls, limit):
    assert avoid_value(analysis(item(cls, limit))).startswith("해당 (")
    assert not avoid_value(analysis(item(cls, limit + 1))).startswith("해당 (")


@pytest.mark.parametrize("cls", ["대간", "기맥"])
def test_nearest_includes_daegan_and_gimaek(cls):
    """통과하지 않는 대간·기맥도 최근접 산줄기로 고른다."""
    a = analysis(item(cls, 700), item("지맥", 3000))
    assert avoid_value(a).startswith(f"가상{cls} ")


def test_crossing_is_avoid():
    assert "대상지 통과" in avoid_value(analysis(item("기맥", 0, cross=120)))


def test_normalize_keeps_input_and_handles_empty():
    old = analysis(item("대간", 80))["ridge"]
    new = ridge.normalize(old)
    assert new["nearest"]["백두대간"]["dist_m"] == 80 and old["items"][0]["cls"] == "대간"
    assert set(ridge.normalize(None)["nearest"]) == set(ridge.CLASSES)


def test_analyze_normalizes_source_values(monkeypatch):
    """분석 단계: 원본 shp 값 '대간'·'기맥' 이 분류별 최근접에 들어간다."""
    from shapely.geometry import LineString, box

    from eia.gisio import Feature

    def feature(cls, x):
        return Feature(LineString([(x, 0), (x, 100)]), {"대분류": cls, "소분류": f"가상{cls}"})

    cfg = {"cls": "대분류", "name": "소분류"}
    monkeypatch.setattr(ridge, "load", lambda p, radius=None: ([feature("대간", 190), feature("기맥", 300)], cfg))
    r = ridge.analyze(box(0, 0, 100, 100))
    assert r["nearest"]["백두대간"]["dist_m"] == 90 and r["nearest"]["기맥"]["dist_m"] == 200
    assert {e["cls"] for e in r["items"]} == {"백두대간", "기맥"}
