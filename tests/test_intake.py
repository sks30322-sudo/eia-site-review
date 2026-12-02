"""취·정수장(재난안전데이터) 후보: 주소 정리, 주변 선별, 위치 저장, API, 판정과 검토문구. 주소는 모두 가상."""
import json

import pytest

from eia import config
from eia.analysis import intake
from eia.rules import flow_rules
from eia.rules.engine import make_content


@pytest.mark.parametrize("raw, expected", [
    ("대구 광역시 가상구 가상동 477번지", "대구광역시 가상구 가상동 477"),
    ("대전시 광역시 가상구 가상동 19-2", "대전광역시 가상구 가상동 19-2"),
    ("강원도 가상군 가상면 가상리 산0-0 (통제구역)", "강원특별자치도 가상군 가상면 가상리"),
    ("충남 연기군 가상면 가상리 38-5", "세종특별자치시 가상면 가상리 38-5"),
    ("청원군 가상면  가상리 1", "청주시 가상면 가상리 1"),
])
def test_clean_address(raw, expected):
    assert intake.clean_address(raw) == expected


def test_parcel_inside_parentheses():
    assert intake.paren_parcel("서울시 가상구 가상로 273 (가상동 701번지)") == "서울특별시 가상구 가상동 701"
    assert intake.paren_parcel("가상시 가상구 가상면 가상길 312-2(가상리 산107)") == "가상시 가상구 가상면 가상리 산107"
    assert intake.paren_parcel("가상시 가상읍 가상리 49-3 (가상강)") is None


@pytest.mark.parametrize("addr, tel, near", [
    ("가상군 가상면 가상리 1", "", True),
    ("먼군 가상면 가상리 1", "", False),
    ("경상북도 가상군 가상면 1", "", False),                 # 이름이 같아도 시도가 다르면 제외
    ("충남 가상군 가상면 1", "041-000-0000", True),
    ("가상면 가상리 1", "041-000-0000", True),                # 시·군이 없으면 지역번호로
    ("가상면 가상리 1", "061-000-0000", False),
    ("가상면 가상리 1", "", True),                            # 알 수 없으면 확인 대상
])
def test_may_be_near(addr, tel, near):
    assert intake.may_be_near({"ADDR": addr, "TELNO": tel}, {"충남"}, {"가상군"}) is near


def test_may_be_near_abolished_county():
    rec = {"ADDR": "충남 연기군 가상면 1"}
    assert intake.may_be_near(rec, {"세종"}, {"세종특별자치시"})


def test_locate_uses_area_code_then_village_fallback(monkeypatch):
    asked = []

    def fake(q):
        asked.append(q)
        return (127.0, 36.5) if q == "충청남도 가상군 가상면 가상리 100" else None

    monkeypatch.setattr(intake.vworld, "geocode", fake)
    monkeypatch.setattr(intake, "_parcel_center", lambda lon, lat: None)      # 필지를 못 찾으면 좌표 그대로(근사)
    assert intake.locate("가상군 가상면 가상2리 999", "041-000-0000") == (127.0, 36.5, True)
    assert asked[0] == "충청남도 가상군 가상면 가상2리 999"
    monkeypatch.setattr(intake.vworld, "geocode", lambda q: (127.1, 36.6))
    assert intake.locate("가상군 가상면 가상리 5") == (127.1, 36.6, True)
    monkeypatch.setattr(intake, "_parcel_center", lambda lon, lat: (127.11, 36.61))   # 필지 중심 사용
    assert intake.locate("가상군 가상면 가상리 5") == (127.11, 36.61, False)


def test_locate_all_does_not_save_temporary_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "cache_dir", lambda sub="": tmp_path)
    monkeypatch.setattr(intake.time, "sleep", lambda s: None)

    def fake(address, tel=""):
        if address == "오류":
            raise intake.LookupFailed(address)
        return None if address == "없음" else (127.0, 36.0, False)

    monkeypatch.setattr(intake, "locate", fake)
    recs = [{"ADDR": a, "TELNO": ""} for a in ("있음", "없음", "오류")]
    found, errors = intake.locate_all(recs)
    assert errors == 1 and found[("있음", "")] and found[("없음", "")] is None
    saved = json.loads(next(tmp_path.glob("geocode_*.json")).read_text(encoding="utf-8"))
    assert set(saved) == {"있음|", "없음|"}


def test_fetch_records_pages_and_error_code(monkeypatch):
    monkeypatch.setattr(intake, "endpoint_key", lambda: ("https://example.invalid/api", "k"))
    pages = [{"header": {"resultCode": "00"}, "totalCount": 3, "body": [1, 2]},
             {"header": {"resultCode": "00"}, "totalCount": 3, "body": [3]}]
    monkeypatch.setattr(intake, "_fetch_page", lambda url: pages.pop(0))
    assert intake.fetch_records() == [1, 2, 3]
    monkeypatch.setattr(intake, "_fetch_page", lambda url: {"header": {"resultCode": "30", "resultMsg": "KEY ERROR"}})
    with pytest.raises(RuntimeError, match="30"):
        intake.fetch_records()


def test_saved_list_is_used_when_refresh_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "cache_dir", lambda sub="": tmp_path)
    monkeypatch.setattr(intake, "fetch_records", lambda: (_ for _ in ()).throw(RuntimeError("down")))
    with pytest.raises(RuntimeError):
        intake.load_records()
    (tmp_path / "records.json").write_text(json.dumps({"fetched": 0, "rows": [1]}), encoding="utf-8")
    assert intake.load_records() == ([1], True)
    monkeypatch.setattr(intake, "fetch_records", lambda: [2])
    assert intake.load_records() == ([2], False)
    assert intake.load_records() == ([2], False)


@pytest.mark.parametrize("body, endpoint", [
    ("URL 주소\n/V2/api/DSSP-IF-10569?serviceKey=sample\n\n서비스키값\nABC123\n",
     "https://www.safetydata.go.kr/V2/api/DSSP-IF-10569"),
    ("ABC123", ""),
])
def test_key_file_formats_and_wildcard(tmp_path, monkeypatch, body, endpoint):
    (tmp_path / "이름이 바뀐_www.safetydata.go.kr.txt").write_text("﻿" + body, encoding="utf-8")
    s = dict(config.settings(), intake_key_file=str(tmp_path / "*safetydata*.txt"))
    monkeypatch.setattr(config, "_settings_cache", s)
    monkeypatch.delenv("EIA_INTAKE_KEY", raising=False)
    config.api_endpoint_key.cache_clear()
    try:
        assert config.api_endpoint_key("intake") == (endpoint, "ABC123")
        assert intake.endpoint_key()[0].endswith("/V2/api/DSSP-IF-10569")
        assert "ABC123" not in config.mask("url?serviceKey=ABC123")
    finally:
        config.api_endpoint_key.cache_clear()


# ------------------------------------------------------------------ 판정·검토문구
def item(rel, flow_m=None, straight=5000, addr="가상군 가상면 가상리 1", approx=False):
    return {"address": addr, "relation": rel, "flow_m": flow_m, "straight_m": straight, "approx": approx,
            "lonlat": [127.0, 36.5]}


def fl(items=(), unlocated=(), **kw):
    base = {"status": "산정", "length_m": 21000, "review": [], "zones": [], "zones_error": None, "intake": None,
            "intake_auto": {"items": list(items), "unlocated": list(unlocated), "errors": 0, "year": "2014"}}
    return dict(base, **kw)


@pytest.mark.parametrize("items, status", [
    ([item("down", 9000)], "review"), ([item("up", 800, straight=600)], "clear"),   # 상류 시설은 제외
    ([item("down", 17000)], "clear"), ([item("none")], "clear"), ([], "clear"),
    ([item("none", approx=True)], "clear"), ([item("unknown")], "clear"),
])
def test_auto_only_downstream_flow_distance(items, status):
    j = flow_rules.judge_auto(fl(items))
    assert j["status"] == status and "직선" not in j["text"] + j["row"] + j["line"]


def test_not_downstream_has_no_confirmation_wording():
    """하류에 없으면 위치 미확인·경로 확인·취수장 위치 확인 필요 문구를 쓰지 않는다."""
    for j in (flow_rules.judge_auto(fl([], unlocated=["모름"])), flow_rules.judge_auto(fl([], review=["저지대"])),
              flow_rules.judge_auto(fl([item("none", approx=True)], unlocated=["모름"]))):
        s = j["text"] + j["row"] + j["line"]
        assert j["status"] == "clear" and not any(w in s for w in ("확인 필요", "미확인", "경로 확인"))


def test_auto_text():
    j = flow_rules.judge_auto(fl([item("down", 12000, addr="뒤"), item("down", 9000, approx=True, addr="앞")]))
    assert "앞 인근 외 1곳" in j["text"] and "하류방향 유하거리 약 9.0km" in j["text"] and "취수장" not in j["text"]
    assert "미확인" not in flow_rules.judge_auto(fl(unlocated=["모름"]))["text"]
    assert "조회 실패" in flow_rules.judge_auto(fl(intake_auto={"error": "x"}))["text"]
    assert flow_rules.judge_auto(fl(intake_auto=None)) is None
    assert flow_rules.judge_auto({"status": "자료 미확보"}) is None


def content(flow_result, manual=None):
    info = {"project_type": "golf", "address": "가상시 가상면 가상리 1", "area_m2": 10000}
    ws = {"title": "상수원보호구역", "name": "가상보호구역", "dist_m": None, "inside": False, "radius_m": 30000}
    return make_content(info, {"protect": {"water_source": ws}, "flow": flow_result}, manual or {})


def rows(c):
    summary = next(r for r in c["summary_table"] if r["label"] == "취수장")["text"]
    check = next(r for r in c["check3"] if r["label"].startswith("지정·공고되지"))["value"]
    box = json.dumps(c, ensure_ascii=False)
    return summary, check, "골프장 입지기준(상수원·취수장" in box


def test_report_uses_candidates_only_without_manual_input():
    summary, check, in_box = rows(content(fl([item("down", 9000)])))
    assert "취·정수장" in summary and check.startswith("검토 필요") and in_box
    c = content(fl([item("none")]))
    summary, check, in_box = rows(c)
    assert "직선" not in summary and check.startswith("해당없음") and not in_box
    summary, check, _ = rows(content(fl([item("down", 9000)]), {"intake_dist_m": 20000, "intake_name": "가상취수장"}))
    assert "가상취수장" in summary and check.startswith("해당없음")
    summary, check, _ = rows(content(fl([item("down", 9000)]), {"intake_location": "36.5, 127.0"}))
    assert "취·정수장" not in summary and "다시 실행" in check
