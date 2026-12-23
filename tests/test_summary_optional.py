"""종합표 'optional' 표시: 문구를 저장해도 양식에 없는 항목 경고가 사라지지 않아야 한다."""
import json
import os
from pathlib import Path

import pytest

from eia import config
from eia.hwpx import build
from eia.rules import make_content


def test_nan_is_not_optional(tmp_path):
    tpl = config.template_path("general")
    if not tpl.exists():
        pytest.skip("양식 없음")
    info = {"address": "테스트도 테스트군 테스트면 테스트리 산1-1", "area_m2": 100000, "zoning": "보전관리지역",
            "date": "2026. 1", "project_type": "general"}
    c = make_content(info, {})
    row = {"ox": "X", "text": "-"}
    c["summary_table"] += [dict(row, label="없는항목가", optional=float("nan")), dict(row, label="없는항목나"),
                           dict(row, label="없는항목다", optional=True)]
    w = [x for x in build(tpl, c, {}, tmp_path / "o.hwpx", "general")["warnings"] if "없는항목" in x]
    assert w == ["종합표 라벨 없음: 없는항목가", "종합표 라벨 없음: 없는항목나"]


@pytest.mark.skipif(not os.environ.get("EIA_OUTPUT_DIR"), reason="EIA_OUTPUT_DIR 미지정")
def test_save_drops_blank_optional():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "src" / "app.py"), default_timeout=120).run()
    next(b for b in at.button if "문구 저장" in b.label).click().run()
    assert not at.exception, at.exception
    p = at.session_state["pj"]
    rows = json.loads((p.dir / "project.json").read_text(encoding="utf-8"))["content"]["summary_table"]
    assert rows and all(r.get("optional", True) is True for r in rows)
