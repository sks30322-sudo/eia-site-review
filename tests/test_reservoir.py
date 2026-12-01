"""저수지·호소는 전용 자료가 없으므로 판정하지 않는다 + 이전 버전의 잘못된 값 보정."""
import json

import pytest

from eia.project import Project
from eia.rules import make_content
from eia.rules.engine import RES_LINE, RES_VALUE, RUNOFF_NEAR, drop_reservoir_claims


def _analysis(local_m=840, old_reservoir=None):
    river = {"name": "시험천", "cat": "지방2급하천", "dist_m": local_m}
    water = {"rivers": [river], "national": None, "local": river, "small": None, "reservoir": old_reservoir,
             "errors": []}
    if old_reservoir is None:
        water["reservoir_status"] = "자료 미확보"
    return {"water": water}


def _texts(o):
    if isinstance(o, dict):
        for v in o.values():
            yield from _texts(v)
    elif isinstance(o, list):
        for v in o:
            yield from _texts(v)
    elif isinstance(o, str):
        yield o


@pytest.mark.parametrize("ptype", ["general", "golf", "solar"])
@pytest.mark.parametrize("local_m", [120, 840])
def test_no_reservoir_judgement(ptype, local_m):
    # 옛 형식의 저수지 값이 남아 있어도 문구에 쓰지 않는다
    a = _analysis(local_m)
    a["water"]["reservoir"] = {"dist_m": 0, "area_m2": 1, "within300": 3}
    c = make_content({"address": "시험리 1", "area_m2": 1000, "project_type": ptype}, a)
    lines = [t for t in _texts(c) if "저수지·호소" in t]
    assert lines and all(RES_VALUE in t or RES_LINE in t for t in lines), lines
    assert next(i for i in c["check3"] if i["label"].startswith("공장 또는 산업단지 이외"))["value"] == RES_VALUE
    if ptype == "golf":
        assert c["golf1"]["6"][1] == "∘ " + RES_VALUE
    if ptype == "solar":
        v = next(i for i in c["solar_careful"] if i["label"] == "토사유출로 인한 수질")["value"]
        assert v == (RUNOFF_NEAR if local_m <= 300 else RES_VALUE)


def test_old_project_is_corrected_and_user_edits_kept(tmp_path, monkeypatch):
    content = {
        "check3": [{"label": "공장 또는 산업단지 이외의 시설인 경우",
                    "value": "해당없음 (저수지·호소 약 720m 이격, 유효저수량 확인 필요)"},
                   {"label": "지하수법", "value": "직접 고친 문구"}],
        "golf1": {"6": ["직접 고친 칸", "∘ 해당없음", "∘ 해당없음", "∘ 해당없음"]},
        "summary_box": [{"head": "○ 수변", "body": ["․ 저수지·호소 대상지 내 위치 (유효저수량 확인 필요)", "직접 고친 줄"]}],
        "review": {"water": [" ․ 저수지·호소 대상지 내 위치 (유효저수량 확인 필요)"], "etc": ["직접 쓴 의견"]},
        "solar_careful": [{"label": "토사유출로 인한 수질", "value": "해당없음"}],
    }
    (tmp_path / "옛대상지").mkdir()
    (tmp_path / "옛대상지" / "project.json").write_text(json.dumps(
        {"site": "옛대상지", "content": content,
         "analysis": _analysis(old_reservoir={"dist_m": 724, "area_m2": 9759607, "within300": 0})},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("EIA_OUTPUT_DIR", str(tmp_path))
    pj = Project.load("옛대상지")
    c, w = pj.content, pj.analysis["water"]
    assert w["reservoir"] is None and w["reservoir_corrected"] and w["map_stale"]
    assert c["check3"][0]["value"] == RES_VALUE and c["check3"][1]["value"] == "직접 고친 문구"
    assert c["golf1"]["6"][:2] == ["직접 고친 칸", "∘ " + RES_VALUE]
    assert c["summary_box"][0]["body"] == ["․ " + RES_LINE, "직접 고친 줄"]
    assert c["review"] == {"water": [" ․ " + RES_LINE], "etc": ["직접 쓴 의견"]}
    assert c["solar_careful"][0]["value"] == RES_VALUE
    assert not [t for t in _texts(c) if "720m" in t or "대상지 내 위치" in t]
    assert drop_reservoir_claims(pj.analysis, pj.content) is False        # 두 번 바꾸지 않음


def test_unchecked_clear_claim_is_not_left_in_review():
    """옛 문구가 '해당없음'뿐이었던 경우(300m 밖)도 저수지 확인 필요를 남긴다."""
    a = _analysis(old_reservoir={"dist_m": 724, "area_m2": 1, "within300": 0})
    c = {"review": {"water": [" ․ 해당없음"], "etc": [" ․ -"]}}
    assert drop_reservoir_claims(a, c)
    assert c["review"] == {"water": [" ․ " + RES_LINE], "etc": [" ․ -"]}
