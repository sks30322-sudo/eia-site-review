"""프로젝트를 바꾸거나 문구를 다시 만들었을 때 이전 입력값이 남아 다른 프로젝트에 저장되지 않아야 한다."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from eia import config
from eia.maps import default_settings
from eia.project import Project
from eia.rules import make_content

APP = str(Path(__file__).resolve().parent.parent / "src" / "app.py")


@pytest.fixture
def out(tmp_path, monkeypatch):
    root = tmp_path / "out"
    data = tmp_path / "data"
    data.mkdir()
    (data / "settings.json").write_text(json.dumps(dict(config.settings()), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("EIA_OUTPUT_DIR", str(root))
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "SETTINGS_PATH", data / "settings.json")
    monkeypatch.setattr(config, "_settings_cache", None)
    for ptype in ("golf", "general", "solar"):
        for s in "가나":
            c = make_content({"address": "테스트리 1", "area_m2": 1000, "zoning": "", "date": "2026. 1",
                              "project_type": ptype}, {})
            c["captions"] = {k: f"{s} {k}" for k in c["captions"]}
            c["title"] = [f"{s} 제목"]
            ms = default_settings()
            ms["slope"]["width_m"] = 1000.0 if s == "가" else 2000.0
            p = Project(site=f"{ptype}{s}", project_type=ptype)
            p.analysis, p.content, p.map_settings = {"eco": {}}, c, ms
            p.save()
    yield root
    config._settings_cache = None


def saved(root, site):
    return json.loads((root / site / "project.json").read_text(encoding="utf-8"))


def click(at, label):
    next(b for b in at.button if label in b.label).click().run()
    assert not at.exception, at.exception


def switch(at, site):
    next(s for s in at.selectbox if site in s.options).select(site).run()
    click(at, "불러오기")
    assert at.session_state["pj"].site == site


def field(at, prefix):
    return next(t for t in at.text_input if (t.key or "").startswith(prefix))


@pytest.mark.parametrize("ptype", ["golf", "general", "solar"])
def test_values_do_not_leak_to_other_project(out, ptype):
    before = saved(out, ptype + "나")
    at = AppTest.from_file(APP, default_timeout=120).run()
    switch(at, ptype + "가")
    field(at, "cap_slope").input("저장 안 한 입력").run()
    at.session_state["build_res"] = None
    switch(at, ptype + "나")
    assert field(at, "cap_slope").value == "나 slope" and "build_res" not in at.session_state
    click(at, "문구 저장")
    after = saved(out, ptype + "나")
    assert after["content"]["captions"] == before["content"]["captions"]
    assert after["content"]["title"] == ["나 제목"]
    assert after["map_settings"]["slope"]["width_m"] == 2000


def test_two_saves_and_regenerate(out):
    at = AppTest.from_file(APP, default_timeout=120).run()
    switch(at, "general가")
    for text in ("첫 번째 수정", "두 번째 수정"):
        field(at, "cap_slope").input(text)
        click(at, "문구 저장")
        assert saved(out, "general가")["content"]["captions"]["slope"] == text
        assert field(at, "cap_slope").value == text
    click(at, "문구 다시 생성")
    new = saved(out, "general가")["content"]["captions"]["slope"]
    assert new != "두 번째 수정" and field(at, "cap_slope").value == new
