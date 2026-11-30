"""보호지역 자료 출처 테스트: API 우선 / API+shp 병합 / API 실패 시 shp 대체 / shp 전용."""
import pytest
from shapely.geometry import Point

from eia import config, gisio, vworld
from eia.analysis import protect

# 우포늪 인근 (습지보호지역·습지주변관리지역·자연공원이 가까움)
P = gisio.reproject(Point(128.40, 35.565), "EPSG:4326", gisio.WORK_CRS).buffer(50)
pytestmark = pytest.mark.skipif(not config.gis_path("각종 보호지역 shp").exists(), reason="NAS 자료 없음")


def test_sources():
    r = protect.analyze(P)
    assert r["wetland"]["source"] == "V-World API + NAS shp"
    assert r["wetland"]["dist_m"] is not None and r["wetland"]["dist_m"] <= 200
    assert r["wetland_mgmt"]["source"] == "V-World API" and r["wetland_mgmt"]["name"].endswith("습지주변관리지역")
    assert r["park"]["source"] == "V-World API" and r["park"]["name"]
    assert r["eco_landscape"]["source"] == "NAS shp"


def test_api_failure_falls_back_to_shp(monkeypatch):
    def boom(*a, **k):
        raise vworld.VWorldError("테스트용 API 장애")
    monkeypatch.setattr(vworld, "get_features", boom)
    r = protect.analyze(P)
    assert r["wetland"]["source"] == "NAS shp" and "API 실패" in r["wetland"]["warning"]   # 병행 항목은 shp로 계속
    assert r["wetland"]["dist_m"] is not None
    for k in ("wildlife", "wildlife_sp", "park", "forest_gene", "baekdu", "wetland_mgmt", "heritage"):
        assert "error" in r[k], k                                        # API 전용 항목은 오류로 표시
