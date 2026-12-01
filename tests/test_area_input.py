"""① 대상지 개요 탭: 면적은 천단위 쉼표로 표시하고, 쉼표가 있든 없든 입력을 숫자로 받는다."""
import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "src" / "app.py")


def _area(at):
    return next(t for t in at.text_input if t.label.startswith("면적(㎡)"))


def test_area_shows_and_accepts_thousands_separator(tmp_path, monkeypatch):
    (tmp_path / "면적시험").mkdir()
    (tmp_path / "면적시험" / "project.json").write_text(
        json.dumps({"site": "면적시험", "area_m2": 580316}), encoding="utf-8")
    monkeypatch.setenv("EIA_OUTPUT_DIR", str(tmp_path))

    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception, at.exception
    assert [t.label for t in at.tabs][:5] == ["① 대상지 개요", "② 종합분석", "③ 항목별 분석도",
                                             "④ 문구 검토·수정", "⑤ 입지검토서(hwpx) 생성"]
    assert _area(at).value == "580,316"

    for typed, shown in (("1234567", "1,234,567"), ("2,500", "2,500"), ("숫자아님", "2,500")):
        _area(at).input(typed).run()
        assert not at.exception, at.exception
        assert _area(at).value == shown
    assert at.session_state["pj"].area_m2 == 2500
    assert any(c.value == "약 756평" for c in at.caption)
