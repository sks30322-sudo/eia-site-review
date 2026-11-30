"""사업 유형별(일반사업·골프장·육상태양광) 검토서 생성 테스트 — NAS 작성예시 양식 사용."""
import json
import zipfile
from pathlib import Path

import pytest
from lxml import etree
from shapely.geometry import shape

from eia import analysis, config
from eia.hwpx import build
from eia.hwpx.builder import HP, txt
from eia.rules import make_content

LOCAL = Path(__file__).resolve().parent / "local" / "regression.json"


@pytest.fixture(scope="module")
def res():
    if not LOCAL.exists():
        pytest.skip("tests/local/regression.json 없음")
    c = json.loads(LOCAL.read_text(encoding="utf-8"))
    return analysis.run(shape(json.loads(Path(c["parcel"]).read_text(encoding="utf-8"))))


def _doc_text(path):
    z = zipfile.ZipFile(path)
    return txt(etree.fromstring(z.read("Contents/section0.xml")))


@pytest.mark.parametrize("ptype", ["general", "golf", "solar"])
def test_build_each_type(res, tmp_path, ptype):
    tpl = config.template_path(ptype)
    if not tpl.exists():
        pytest.skip(f"양식 없음: {tpl}")
    info = {"address": "테스트도 테스트군 테스트면 테스트리 산1-1", "area_m2": 100000, "zoning": "보전관리지역",
            "date": "2026. 1", "project_type": ptype}
    c = make_content(info, res)
    assert c["project_type"] == ptype
    out = build(tpl, c, {}, tmp_path / f"{ptype}.hwpx", ptype)
    assert out["residual"] == [], out["residual"]                      # 작성예시의 다른 사업지 문구 잔존 없음
    assert not [w for w in out["warnings"] if not w.startswith("지도 없음")], out["warnings"]
    body = _doc_text(out["path"])
    assert "테스트리 산1-1" in body
    if ptype == "golf":
        assert "골프장" in body and "review" not in c
    else:
        assert c["review"]["policy"] and c["review"]["nature"][0] in body
    if ptype == "solar":
        assert any(v["label"].startswith("백두대간") for v in c["solar_avoid"])
        assert c["slope_table"]["area"][-1] == "100,000"
        assert c["solar_avoid"][0]["value"] in body
