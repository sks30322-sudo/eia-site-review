"""경계를 바꾸면 이전 경계의 분석·도면·문구가 남지 않아야 하고, 연달아 고친 입력값이 사라지지 않아야 한다."""
import json
from pathlib import Path

import pytest
from shapely.geometry import box
from streamlit.testing.v1 import AppTest

from eia import config, parcel
from eia.project import Project
from eia.rules import make_content

APP = str(Path(__file__).resolve().parent.parent / "src" / "app.py")
OLD, NEW = box(127.0, 36.8, 127.003, 36.803), box(128.5, 35.5, 128.51, 35.51)


@pytest.fixture
def pj(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (data / "settings.json").write_text(json.dumps(dict(config.settings()), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("EIA_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "SETTINGS_PATH", data / "settings.json")
    monkeypatch.setattr(config, "_settings_cache", None)
    p = Project(site="시험", address="시험리 1", project_type="general", zoning="농림지역")
    p.set_geom(OLD)
    p.area_m2 = 100.0
    p.analysis = {"eco": {"grade1_pct": 12.3, "grade2_pct": 1.0, "grade3_incl_pct": 86.7}}
    p.content = make_content(p.info(), p.analysis)
    p.content["title"] = ["직접 고친 제목"]
    p.maps, p.map_style, p.map_settings = {"eco": "x.jpg"}, {"eco": 3}, {"eco": {"width_m": 9999.0}}
    p.manual = {"zoning_auto": True, "intake_name": "시험취수장"}
    p.save()
    yield p
    config._settings_cache = None


def backups(p):
    return list(p.dir.glob("project_경계변경전_*.json"))


def test_new_boundary_clears_results_and_keeps_backup(pj):
    assert pj.set_geom(NEW) is True
    assert (pj.analysis, pj.maps, pj.map_style, pj.map_settings, pj.content) == ({}, {}, {}, {}, None)
    assert pj.zoning == "" and pj.area_m2 == 0 and pj.manual == {"intake_name": "시험취수장"}
    old = json.loads(backups(pj)[0].read_text(encoding="utf-8"))
    assert old["content"]["title"] == ["직접 고친 제목"] and old["analysis"]["eco"]["grade1_pct"] == 12.3
    pj.save()
    assert Project.list_sites() == ["시험"]                 # 보관 파일은 목록에 나오지 않음


def test_same_boundary_keeps_results(pj):
    p = Project.load("시험")
    assert p.set_geom(OLD) is False
    assert p.analysis and p.content and p.maps and p.area_m2 == 100 and not backups(p)


def test_typed_zoning_is_kept(pj):
    pj.manual["zoning_auto"] = False
    pj.set_geom(NEW)
    assert pj.zoning == "농림지역"


def test_screen_boundary_change(pj, monkeypatch):
    monkeypatch.setattr(parcel, "from_addresses", lambda adds: (NEW, [{}]))
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert any("경계를 바꾸면" in c.value for c in at.caption)
    next(b for b in at.button if b.label == "필지 조회").click().run()
    assert not at.exception, at.exception
    p = Project.load("시험")
    assert p.geom.equals(NEW) and p.analysis == {} and p.content is None and p.area_m2 > 100
    assert backups(p)


@pytest.mark.parametrize("label,get", [
    ("대표 주소", lambda p: p.address), ("용도지역", lambda p: p.zoning), ("작성년월", lambda p: p.date),
    ("취수장 명칭", lambda p: p.manual["intake_name"]), ("취수장 위치", lambda p: p.manual["intake_location"]),
    ("DEM GeoTIFF", lambda p: p.manual["dem_tif"])])
def test_consecutive_edits(pj, label, get):
    at = AppTest.from_file(APP, default_timeout=120).run()
    field = lambda: next(t for t in at.text_input if t.label.startswith(label))
    for v in ("AAA", "BBB", "CCC"):
        field().set_value(v).run()
        assert not at.exception, at.exception
        assert get(at.session_state["pj"]) == v and field().value == v


def test_field_follows_outside_change(pj, monkeypatch):
    from eia import pipeline

    def fill(p, force=False):
        p.zoning = "계획관리지역"
        return ""
    monkeypatch.setattr(pipeline, "fill_zoning", fill)
    at = AppTest.from_file(APP, default_timeout=120).run()
    field = lambda: next(t for t in at.text_input if t.label == "용도지역")
    field().set_value("직접 입력").run()
    next(b for b in at.button if b.label == "V-World 조회").click().run()
    assert field().value == "계획관리지역" == at.session_state["pj"].zoning


def test_failed_protect_layer_is_shown(pj):
    pj.analysis["protect"] = {"park": {"title": "자연공원", "error": "시간 초과", "inside": False, "dist_m": None}}
    pj.save()
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception, at.exception
    assert any("자연공원" in e.value for e in at.error)


@pytest.mark.parametrize("address,name", [("시험리 1/2", "시험리 1_2"), ("시험리? 1", "시험리_ 1"), ("시험리 1", "시험리 1")])
def test_file_name(pj, address, name):
    pj.address = address
    assert pj.hwpx_path.parent == pj.dir and pj.hwpx_path.name == f"{name}_환경입지검토서.hwpx"


def test_bad_site_name_is_blocked(pj):
    at = AppTest.from_file(APP, default_timeout=120).run()
    next(r for r in at.radio if "새 프로젝트" in r.options).set_value("새 프로젝트").run()
    name = lambda v: next(t for t in at.text_input if t.label.startswith("대상지명")).set_value(v).run()
    button = lambda: next(b for b in at.button if b.key == "make_site")
    name("가/나")
    assert button().disabled
    name("가나")
    assert not button().disabled
