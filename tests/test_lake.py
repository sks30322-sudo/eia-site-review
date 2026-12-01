"""저수지·호소: 수치지형도 호수/저수지(N3A_E0052114) shp가 있을 때만 거리를 판정한다 (시험용 도형)."""
import pytest
import shapefile
from pyproj import CRS
from shapely.geometry import box

from eia import config
from eia.analysis import reservoir_spec, water
from eia.rules import make_content
from eia.rules.engine import RES_VALUE, lake_dist

SITE = box(200000, 500000, 200200, 500200)                     # EPSG:5186


def _write(folder, x0, size=100, name="시험저수지"):
    folder.mkdir(parents=True)
    base = folder / "N3A_E0052114"
    with shapefile.Writer(str(base), shapeType=shapefile.POLYGON, encoding="cp949") as w:
        w.field("UFID", "C", 40)
        w.field("NAME", "C", 60)
        w.poly([[(x0, 500000), (x0, 500000 + size), (x0 + size, 500000 + size), (x0 + size, 500000), (x0, 500000)]])
        w.record("test", name)
    base.with_suffix(".prj").write_text(CRS.from_epsg(5186).to_wkt(), encoding="utf-8")


def test_distance_format():
    assert [lake_dist(m) for m in (0, 30, 724, 1562)] == [
        "대상지 내 위치", "약 0.03km 이격", "약 0.7km 이격", "약 1.6km 이격"]


def test_no_layer_stays_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "roots", lambda: [tmp_path])
    assert water.lakes(SITE) == (None, "자료 미확보")


def test_far_only_is_not_judged_as_none(tmp_path, monkeypatch):
    _write(tmp_path / "하천관련" / "하천수계도" / "N3A_E0052114", 300000)       # 다른 지역 자료
    monkeypatch.setattr(config, "roots", lambda: [tmp_path])
    res, status = water.lakes(SITE)
    assert res is None and "확인 필요" in status


def test_nearest_across_several_files(tmp_path, monkeypatch):
    _write(tmp_path / "하천관련" / "하천수계도" / "A_E0052114", 201700)         # 1,500m
    _write(tmp_path / "하천관련" / "하천수계도" / "B_E0052114", 200900)         # 700m (파일 이름 같음)
    monkeypatch.setattr(config, "roots", lambda: [tmp_path])
    res, status = water.lakes(SITE)
    assert status == water.RESERVOIR_TOPO and res["dist_m"] == 700 and res["count"] == 2 and res["within300"] == 0


def test_unnamed_water_is_not_a_reservoir(tmp_path, monkeypatch):
    base = tmp_path / "하천관련" / "하천수계도"
    _write(base / "a_E0052114", 200210, size=10, name="")        # 10m 앞의 100㎡ 이름 없는 수면 → 무시
    _write(base / "b_E0052114", 200300, size=80, name="")        # 100m 앞의 6,400㎡ 이름 없는 수면 → 알림
    _write(base / "c_E0052114", 201700)                          # 1,500m 저수지
    monkeypatch.setattr(config, "roots", lambda: [tmp_path])
    res, _ = water.lakes(SITE)
    assert res["name"] == "시험저수지" and res["dist_m"] == 1500
    assert res["unnamed_near"] == {"dist_m": 100, "area_m2": 6400}


@pytest.mark.parametrize("dist, unnamed, judged", [
    (724, None, "해당없음 (최근접 저수지·호소 시험저수지 약 0.7km 이격)"),
    (160, None, "검토 필요 (최근접 저수지·호소 시험저수지 약 0.2km 이격, 유효저수량 확인 필요)"),
    (724, {"dist_m": 150, "area_m2": 6400}, "확인 필요 (이름 없는 수면 6,400㎡ 약 0.1km 이격, 저수지 해당 여부)"),
    (None, None, "해당없음 (반경 5km 내 이름 있는 저수지·호소 없음)"),
])
def test_text_with_topographic_boundary(dist, unnamed, judged):
    a = {"water": {"rivers": [], "national": None, "local": None, "small": None, "errors": [],
                   "reservoir": {"name": None if dist is None else "시험저수지", "dist_m": dist, "area_m2": 1000,
                                 "count": 1, "within300": 0, "radius_m": 5000, "unnamed_near": unnamed},
                   "reservoir_status": water.RESERVOIR_TOPO}}
    c = make_content({"address": "시험리 1", "area_m2": 1000, "project_type": "golf"}, a)
    v = next(i for i in c["check3"] if i["label"].startswith("공장 또는 산업단지 이외"))["value"]
    assert v == judged and RES_VALUE not in str(c)


def _row(name, loc, full_ha, eff, code="1"):
    return {"표준코드": code, "시설명": name, "소재지": loc, "만수면적": str(full_ha), "유효저수량": str(eff)}


def test_storage_match_needs_region_name_and_area():
    table = [_row("시험", "시험남도 가상시 가상면 시험리", 3.2, 90.3),
             _row("시험", "시험북도 모의시 모의읍 시험리", 3.2, 500, "2")]            # 같은 이름, 다른 지역
    addr = "시험남도 가상시 가상면 다른리"
    assert reservoir_spec.match("시험저수지", 28000, addr, table)["eff_1000m3"] == 90.3
    assert reservoir_spec.match("가상시험저수지", 28000, addr, table)["eff_1000m3"] == 90.3
    assert reservoir_spec.match("다른저수지", 28000, addr, table) is None            # 이름 불일치
    assert reservoir_spec.match("시험저수지", 6000, addr, table) is None             # 면적 불일치
    assert reservoir_spec.match("시험저수지", 28000, "시험남도 가상시 다른면 시험리", table) is None   # 읍·면 불일치
    dup = table + [_row("시험", "시험남도 가상시 가상면 또다른리", 3.0, 70, "3")]
    assert reservoir_spec.match("시험저수지", 28000, addr, dup) is None              # 후보 2건이면 연결하지 않음


@pytest.mark.parametrize("eff, expect", [
    (90.3, "해당없음 (시험저수지 약 0.2km 이격·유효저수량 약 9.0만㎥ — 30만㎥ 미만)"),
    (523.5, "검토 필요 (시험저수지 약 0.2km 이격, 유효저수량 약 52.4만㎥)"),
    (None, "검토 필요 (최근접 저수지·호소 시험저수지 약 0.2km 이격, 유효저수량 확인 필요)"),
])
def test_storage_threshold(eff, expect):
    res = {"name": "시험저수지", "dist_m": 160, "area_m2": 1, "count": 1, "within300": 1, "radius_m": 5000,
           "unnamed_near": None, "eff_1000m3": eff,
           "near": [{"name": "시험저수지", "dist_m": 160, "eff_1000m3": eff}]}
    a = {"water": {"rivers": [], "national": None, "local": None, "small": None, "errors": [],
                   "reservoir": res, "reservoir_status": water.RESERVOIR_TOPO}}
    c = make_content({"address": "시험리 1", "area_m2": 1000, "project_type": "golf"}, a)
    assert next(i for i in c["check3"] if i["label"].startswith("공장 또는 산업단지 이외"))["value"] == expect
    assert c["golf1"]["6"][1] == "∘ " + expect

