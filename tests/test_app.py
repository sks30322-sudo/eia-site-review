"""Streamlit 화면 스모크 테스트 (AppTest). 저장된 프로젝트 1건이 있어야 한다.

EIA_OUTPUT_DIR 에 project.json 이 있는 폴더를 지정해 실행:
  set EIA_OUTPUT_DIR=...\\out && .venv\\Scripts\\python -m pytest tests -q
"""
import os
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "src" / "app.py")
pytestmark = pytest.mark.skipif(not os.environ.get("EIA_OUTPUT_DIR"), reason="EIA_OUTPUT_DIR 미지정")


def test_loads_project_and_tabs():
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception, at.exception
    assert at.title[0].value and not at.title[0].value.startswith("🗺️")
    assert len(at.tabs) == 5
    # 분석 탭 지표
    labels = [m.label for m in at.metric]
    assert "생태자연도 2등급" in labels and "경사 25° 이상" in labels


def test_content_form_save():
    at = AppTest.from_file(APP, default_timeout=120).run()
    form_btn = [b for b in at.button if "문구 저장" in b.label]
    assert form_btn, "문구 저장 버튼 없음"
    form_btn[0].click().run()
    assert not at.exception, at.exception
