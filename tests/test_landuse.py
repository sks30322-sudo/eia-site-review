"""토지이용계획(지역지구) 분류: 접함 제외, 국계법/다른 법령 구분, 법령 이름 대응."""
from eia.analysis import landuse
from eia.rules.engine import zoning_content


def test_law_of():
    assert landuse.law_of("UQA430", "자연녹지지역") == landuse.NATIONAL_LAW
    assert landuse.law_of("UQV820", "골프장") == landuse.NATIONAL_LAW
    assert landuse.law_of("UFM110", "임업용산지") == "산지관리법"
    assert landuse.law_of("UMZ100", "가축사육제한구역") == "가축분뇨의 관리 및 이용에 관한 법률"
    assert landuse.law_of("XXX", "처음 보는 구역") is None


def test_lookup_filters_touching(monkeypatch):
    monkeypatch.setattr(landuse.config, "api_key", lambda n: "K")
    monkeypatch.setattr(landuse, "pnus_of", lambda g: [("1", 100.0), ("2", 50.0)])

    def fake(pnu, key):
        base = [dict(prposAreaDstrcCode="UQB300", prposAreaDstrcCodeNm="보전관리지역", cnflcAtNm="저촉"),
                dict(prposAreaDstrcCode="UFR120", prposAreaDstrcCodeNm="수원함양보호구역", cnflcAtNm="접함"),
                dict(prposAreaDstrcCode="UFM110", prposAreaDstrcCodeNm="임업용산지", cnflcAtNm="포함")]
        return base if pnu == "1" else base[:1]
    monkeypatch.setattr(landuse, "_ned", fake)
    r = landuse.lookup(None)
    assert r["national"] == ["보전관리지역"]
    assert [o["name"] for o in r["other"]] == ["임업용산지"]          # 접함(수원함양보호구역)은 제외
    assert r["other"][0]["law"] == "산지관리법" and not r["unknown_law"]


def test_zoning_content_lines():
    c = zoning_content({"national": ["농림지역"], "other": [{"name": "임업용산지", "law": "산지관리법"},
                                                             {"name": "특이구역", "law": None}]})
    assert c["national"] == ["○ 농림지역"]
    assert c["other"] == ["○ 임업용산지<산지관리법>", "○ 특이구역"]
    assert zoning_content(None)["national"][0].startswith("○ 확인 필요")
    assert zoning_content({"error": "x"})["national"][0].startswith("○ 확인 필요")


def test_zoning_sentence():
    from eia.rules.engine import zoning_sentence
    lu = {"national": ["도시지역", "보전관리지역", "농림지역", "지구단위계획구역"],
          "other": [{"name": "임업용산지"}, {"name": "가축사육제한구역"}, {"name": "상대보호구역"}]}
    t = zoning_sentence(lu)
    assert "보전관리지역, 농림지역" in t and "도시지역" not in t and "3건" in t
    assert zoning_sentence(None) == "" and zoning_sentence({"error": "x"}) == ""


def test_geom_filter_stays_short_for_complex_parcel():
    """꼭짓점이 많은 대상지도 주소창에 실을 길이(414 방지) 이내."""
    import numpy as np
    from shapely.geometry import Polygon
    from eia import vworld
    ang = np.linspace(0, 2 * np.pi, 6000)
    g = Polygon([(127 + (0.004 + 0.0008 * np.sin(a * 90)) * np.cos(a), 35 + (0.004 + 0.0008 * np.sin(a * 90)) * np.sin(a))
                 for a in ang])
    f = vworld.geom_filter(g)
    assert len(f) <= vworld.MAX_FILTER_LEN + 120 and f.startswith(("POLYGON", "BOX"))
    small = Polygon([(127, 35), (127.001, 35), (127.001, 35.001)])
    assert vworld.geom_filter(small).startswith("POLYGON")
