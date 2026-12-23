"""프로젝트를 목록에서만 삭제: 작업 폴더·파일은 그대로, 다시 표시 가능, 같은 이름으로 만들어도 덮어쓰지 않음."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from eia import config
from eia.project import Project

APP = str(Path(__file__).resolve().parent.parent / "src" / "app.py")


@pytest.fixture
def out(tmp_path, monkeypatch):
    root = tmp_path / "out"
    for s in ("가", "나"):
        (root / s).mkdir(parents=True)
        (root / s / "project.json").write_text(json.dumps({"site": s, "address": f"{s} 주소"}), encoding="utf-8")
        (root / s / "a.hwpx").write_text("x")
    data = tmp_path / "data"
    data.mkdir()
    (data / "settings.json").write_text(json.dumps(dict(config.settings()), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("EIA_OUTPUT_DIR", str(root))
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "SETTINGS_PATH", data / "settings.json")
    monkeypatch.setattr(config, "_settings_cache", None)
    yield root
    config._settings_cache = None


def _files(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _run():
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception, at.exception
    return at


def test_hide_keeps_files_and_restores(out):
    before = _files(out)
    at = _run()
    assert at.session_state["pj"].site == "가"
    at.button(key="hide_site").click().run()
    assert not at.exception, at.exception
    assert _files(out) == before                                   # 파일은 한 글자도 바뀌지 않음
    assert Project.list_sites() == ["나"] and at.session_state["pj"].site == "나"
    config._settings_cache = None                                  # 프로그램을 다시 켜도 유지
    assert Project.list_sites() == ["나"] and Project.list_sites(hidden=True) == ["가"]
    at.button(key="unhide_site").click().run()
    assert not at.exception and Project.list_sites() == ["가", "나"]


def test_hide_all(out):
    for s in ("가", "나"):
        Project.set_hidden(s, True)
    at = _run()
    assert "pj" not in at.session_state and at.sidebar.radio[0].value == "새 프로젝트"


def test_same_name_loads_instead_of_overwriting(out):
    Project.set_hidden("가", True)
    before = _files(out)
    at = _run()
    at.sidebar.radio[0].set_value("새 프로젝트").run()
    next(t for t in at.text_input if t.label.startswith("대상지명")).set_value("가").run()
    at.button(key="make_site").click().run()
    assert not at.exception, at.exception
    assert at.session_state["pj"].address == "가 주소" and _files(out) == before
    assert Project.list_sites() == ["가", "나"]
