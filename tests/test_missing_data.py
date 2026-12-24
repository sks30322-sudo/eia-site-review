"""자료 조회에 실패한 항목은 '해당없음'이 아니라 '확인 필요'로 적어야 한다."""
import copy

import pytest

from eia.rules.engine import make_content, zoning_sentence

KEYS = ("wetland", "wetland_mgmt", "water_source", "wildlife", "wildlife_sp", "park", "forest_gene", "baekdu",
        "forest_protect", "heritage", "eco_landscape", "riparian", "migratory", "census", "inland_wetland")


def full():
    """모든 자료가 조회됐고 걸리는 것이 하나도 없는 대상지."""
    return {
        "eco": {"grade1_pct": 0.0, "grade2_pct": 0.0, "grade3_incl_pct": 100.0, "special_pct": 0.0},
        "ridge": {"items": [], "crossing": [], "nearest": {}},
        "basin": {"main": {"name": "시험A", "label": "시험 수계"}, "special_in": []},
        "protect": {k: {"title": k, "inside": False, "dist_m": None, "name": None, "radius_m": 30000} for k in KEYS},
        "water": {"rivers": [], "national": None, "local": None, "small": None, "errors": [],
                  "reservoir_status": "수치지형도", "reservoir": {"dist_m": None, "radius_m": 5000, "near": []}},
        "slope": {"ge15": 0.0, "ge20": 0.0, "ge25": 0.0, "mean": 2.0, "reference_only": False, "bins": {"0~5": 100.0}},
        "forest": {"type": {}, "age": {}},
        "landslide": {"grade_pct": {"1": 0, "2": 0, "3": 0, "4": 0}, "g12_pct": 0},
    }


def content(a, ptype):
    return make_content({"address": "시험리 1", "area_m2": 1000, "zoning": "계획관리지역", "date": "2026. 1",
                         "project_type": ptype}, a)


def value(c, table, label):
    row = next(r for r in c[table] if label in r["label"])
    return row.get("value") or f"{row['ox']} {row['text']}"


# (실패한 자료, 유형, 표, 항목)
ROWS = [
    ("eco", "golf", "summary_table", "생태자연도 1등급"), ("eco", "golf", "check2", "Ⅰ등급"), ("eco", "golf", "check2", "Ⅱ등급"),
    ("eco", "solar", "solar_avoid", "1등급"), ("eco", "solar", "solar_avoid", "2등급이면서"),
    ("eco", "solar", "solar_careful", "2등급지"),
    ("ridge", "golf", "summary_table", "정맥"), ("ridge", "golf", "check1", "정맥"),
    ("ridge", "solar", "solar_avoid", "정맥"), ("ridge", "solar", "solar_careful", "주요 능선"),
    ("ridge", "solar", "solar_careful", "능선부"),
    ("slope", "solar", "solar_avoid", "경사도 15"),
    ("basin", "golf", "check1", "수질보전특별대책"), ("basin", "golf", "summary_table", "팔당"),
    ("rivers", "golf", "check3", "하천법"), ("rivers", "solar", "solar_careful", "토사유출"),
    *[("protect", "golf", "check1", x) for x in
      ("자연공원", "생태경관", "습지보호", "야생생물특별", "상수원보호", "수변구역", "문화재")],
    *[("protect", "golf", "check2", x) for x in ("습지주변", "생태경관", "자연공원", "야생동식물보호", "생태계변화")],
    *[("protect", "golf", "summary_table", x) for x in ("습지보호", "야생생물", "산림유전자원", "센서스", "철새")],
    *[("protect", "solar", "solar_avoid", x) for x in ("정맥", "생태경관보전지역, 야생", "문화재")],
    *[("protect", "solar", "solar_careful", x) for x in ("반경 1km", "생태계변화", "랜드마크")],
]


def broken(key, how):
    a = full()
    if key == "rivers":
        a["water"]["errors"] = ["하천망(V-World): 시간 초과"]
    elif how == "missing":
        a.pop(key)
    elif key == "protect":
        for v in a["protect"].values():
            v["error"] = "자료 조회 실패"
    else:
        a[key] = {"error": "시간 초과"}
    return a


@pytest.mark.parametrize("how", ["error", "missing"])
@pytest.mark.parametrize("key,ptype,table,label", ROWS)
def test_failed_source_is_not_clear(key, ptype, table, label, how):
    ok = value(content(full(), ptype), table, label)
    assert "확인 필요" not in ok                         # 자료가 있으면 종전대로 판정
    v = value(content(broken(key, how), ptype), table, label)
    assert "확인 필요" in v and "해당없음" not in v and not v.startswith("X ")


@pytest.mark.parametrize("key,row,slot", [("slope", "2", 0), ("eco", "4", 0), ("eco", "4", 1), ("rivers", "6", 0),
                                          ("rivers", "6", 2), ("protect", "6", 3), ("ridge", "8", 0)])
def test_golf_table(key, row, slot):
    assert "해당없음" in content(full(), "golf")["golf1"][row][slot]
    assert "확인 필요" in content(broken(key, "error"), "golf")["golf1"][row][slot]


@pytest.mark.parametrize("ptype", ["general", "solar"])
@pytest.mark.parametrize("key", ["eco", "ridge", "basin", "protect", "rivers"])
def test_review_mentions_missing_source(key, ptype):
    text = lambda a: str(content(a, ptype)["review"])
    assert "확인 필요" not in text(full()) and "확인 필요" in text(broken(key, "error"))


def test_one_failed_layer_only():
    a = full()
    a["protect"]["wildlife_sp"].update(error="조회 실패", title="야생생물특별보호구역")
    a["protect"]["wildlife"].update(dist_m=700, name="시험", title="야생생물보호구역")
    c = content(a, "solar")
    assert value(c, "summary_table", "야생생물") == "- 최근접 약 700m 이격, 일부 자료 확인 필요"
    v = value(c, "solar_careful", "반경 1km")
    assert v.startswith("해당 (야생생물보호구역 약 700m)") and "야생생물특별보호구역 자료 확인 필요" in v
    assert value(c, "check1", "자연공원") == "해당없음"


def test_slope_table_without_slope():
    assert content(broken("slope", "error"), "solar")["slope_table"]["pct"] == ["-"] * 6


def test_ridge_caption():
    assert content(full(), "golf")["captions"]["ridge"] == " ‣ 반경 내 산줄기 없음"
    a = full()
    a["ridge"]["items"] = [{"name": "시험지맥", "cls": "지맥", "dist_m": 500, "cross_m": 0}]
    assert content(a, "golf")["captions"]["ridge"] == " ‣ 대상지로부터 시험지맥(지맥) 약 500m 이격되어 있음"


def test_zoning_sentence_count():
    s = lambda n: zoning_sentence({"national": ["계획관리지역"], "other": [{"name": f"구역{i}"} for i in range(n)]})
    assert "구역0, 구역1 등 3건의 다른 법령" in s(3) and "구역0, 구역1의 다른 법령" in s(2)


def test_old_forest_includes_7th_class():
    from eia.maps.layers import AG_COL
    a = full()
    a["forest"]["age"] = {"4영급": 50.0, "5영급": 10.0, "6영급": 5.0, "7영급": 2.5}
    assert "5영급 이상이 17.5%" in str(content(a, "general")["review"]["etc"])
    assert "7영급" in AG_COL
