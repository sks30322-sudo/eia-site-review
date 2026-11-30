"""회귀 테스트: 기준 대상지의 분석값이 기대값과 같은지 확인.

기준 대상지와 기대값은 저장소에 올리지 않는다(사업지 정보). 로컬 파일 tests/local/regression.json:
{
  "parcel": "대상지 폴리곤 GeoJSON(4326) 경로",
  "expect": {"eco2": 96.2, "eco3": 3.8, "ridge": ["지맥명", 654], "jeongmaek_m": 17900, "basin": "단위유역",
             "water_source_m": 10700, "wildlife_m": 11700, "forest_gene_m": 20500,
             "local_river": ["하천명", 840], "small_river": "소하천명",
             "broadleaf": 87.9, "age5": 70.5, "forest_uncovered": 3.7,
             "slope": [20.5, 3.8, 15.6]}
}
NAS·API 키(설정)와 인터넷이 필요하다.
"""
import json
from pathlib import Path

import pytest
from shapely.geometry import shape

from eia import analysis

LOCAL = Path(__file__).resolve().parent / "local" / "regression.json"
TOL = 0.5      # %p


@pytest.fixture(scope="module")
def case():
    if not LOCAL.exists():
        pytest.skip("tests/local/regression.json 없음")
    c = json.loads(LOCAL.read_text(encoding="utf-8"))
    g = shape(json.loads(Path(c["parcel"]).read_text(encoding="utf-8")))
    return analysis.run(g), c["expect"]


def test_no_errors(case):
    res, _ = case
    errs = {k: v["error"] for k, v in res.items() if isinstance(v, dict) and v.get("error")}
    assert not errs, errs


def test_eco(case):
    res, e = case
    assert abs(res["eco"]["grade2_pct"] - e["eco2"]) <= TOL
    assert abs(res["eco"]["grade3_incl_pct"] - e["eco3"]) <= TOL


def test_ridge(case):
    res, e = case
    c = res["ridge"]["crossing"]
    assert c and c[0]["name"] == e["ridge"][0] and abs(c[0]["cross_m"] - e["ridge"][1]) <= 10
    assert abs(res["ridge"]["nearest"]["정맥"]["dist_m"] - e["jeongmaek_m"]) <= 200


def test_basin(case):
    res, e = case
    assert res["basin"]["main"]["name"] == e["basin"]


def test_protect(case):
    res, e = case
    p = res["protect"]
    assert abs(p["water_source"]["dist_m"] - e["water_source_m"]) <= 200
    assert abs(p["wildlife"]["dist_m"] - e["wildlife_m"]) <= 200
    assert abs(p["forest_gene"]["dist_m"] - e["forest_gene_m"]) <= 200
    assert p["heritage"].get("error") is None


def test_water(case):
    res, e = case
    w = res["water"]
    assert w["local"]["name"] == e["local_river"][0] and abs(w["local"]["dist_m"] - e["local_river"][1]) <= 20
    assert w["small"]["name"] == e["small_river"]


def test_forest(case):
    res, e = case
    f = res["forest"]
    assert abs(f["type"]["활엽수림"] - e["broadleaf"]) <= TOL
    assert abs(f["age"]["5영급"] - e["age5"]) <= TOL
    assert abs(f["uncovered_pct"] - e["forest_uncovered"]) <= TOL


def test_slope(case):
    res, e = case
    s = res["slope"]
    g20, g25, mean = e["slope"]
    assert abs(s["ge20"] - g20) <= TOL and abs(s["ge25"] - g25) <= TOL and abs(s["mean"] - mean) <= TOL


def test_rules_and_build(case, tmp_path):
    from eia import config
    from eia.hwpx import build
    from eia.rules import make_content
    res, _ = case
    c = make_content({"address": "테스트도 테스트군 테스트면 테스트리 산1-1", "area_m2": 100000,
                      "zoning": "보전관리지역", "date": "2026. 1"}, res)
    out = build(config.template_path(), c, {}, tmp_path / "t.hwpx")
    assert out["residual"] == [], out["residual"]
    assert not [w for w in out["warnings"] if not w.startswith("지도 없음")]
