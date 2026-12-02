"""용도지역: V-World 용도지역도 중첩 비율과 문구."""
from shapely.geometry import box

from eia import pipeline
from eia.analysis import zoning
from eia.project import Project


def test_lookup_shares_and_text(monkeypatch):
    site = box(127.0, 36.0, 127.001, 36.001)
    left = box(126.99, 35.99, 127.0004, 36.01)          # 약 40%
    right = box(127.0004, 35.99, 127.01, 36.01)         # 약 60%
    sliver = box(127.0, 36.0, 127.00001, 36.001)        # 1% 미만 조각

    def fake(layer, wkt, size=100):
        data = {"LT_C_UQ112": [("계획관리지역", right)], "LT_C_UQ114": [("자연환경보전지역", left)],
                "LT_C_UQ113": [("농림지역", sliver)]}.get(layer, [])
        return [{"properties": {"uname": n}, "geometry": g.__geo_interface__} for n, g in data]

    monkeypatch.setattr(zoning.vworld, "get_features", fake)
    rows = zoning.lookup(site)
    assert [r["name"] for r in rows] == ["계획관리지역", "자연환경보전지역"]
    assert zoning.text(rows).startswith("계획관리지역(") and "자연환경보전지역(" in zoning.text(rows)
    assert zoning.text([{"name": "보전관리지역", "pct": 100.0}]) == "보전관리지역"
    assert zoning.text([]) == ""


def test_typed_zoning_is_not_overwritten(monkeypatch):
    monkeypatch.setattr(zoning, "lookup", lambda g: [{"name": "계획관리지역", "pct": 100.0}])
    pj = Project(site="t", parcel=box(127, 36, 127.001, 36.001).__geo_interface__, zoning="직접입력")
    assert pipeline.fill_zoning(pj) == "" and pj.zoning == "직접입력"
    assert pipeline.fill_zoning(pj, force=True) == "" and pj.zoning == "계획관리지역" and pj.manual["zoning_auto"]
    pj.zoning = ""
    pj.manual["zoning_auto"] = False
    pipeline.fill_zoning(pj)
    assert pj.zoning == "계획관리지역"
