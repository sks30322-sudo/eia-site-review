"""hwpx 제목 줄 밀림·표 선 굵기: 표지 대상지명과 번호 제목은 한 줄, 표의 선은 안쪽·바깥쪽이 각각 같은 굵기."""
import re

import pytest

from eia import config, layout
from eia.hwpx import build
from eia.hwpx.builder import HH, HP, HwpxReport, txt
from eia.hwpx.fit import Fitter
from eia.rules import make_content

SHORT = "테스트시 테스트읍 테스트리 산12-3번지 일원(골프장)"
LONG = "테스트광주통합특별시 테스트군 테스트읍 테스트리 산111-11번지 일원(골프장)"


def report(tmp_path, ptype, title):
    tpl = config.template_path(ptype)
    if not tpl.exists():
        pytest.skip("양식 없음")
    c = make_content({"address": "테스트도 테스트군 테스트면 테스트리 산1-1", "area_m2": 100000,
                      "zoning": "보전관리지역", "date": "2026. 1", "project_type": ptype}, {})
    c["title"][0] = title
    res = build(tpl, c, {}, tmp_path / "o.hwpx", ptype)
    return HwpxReport(tmp_path / "o.hwpx"), res


@pytest.mark.parametrize("ptype", ["golf", "general", "solar"])
@pytest.mark.parametrize("title", [SHORT, LONG])
def test_titles_stay_on_one_line(tmp_path, ptype, title):
    d, res = report(tmp_path, ptype, title)
    fx = Fitter(d)
    t = d.title_table()
    cell = d.cell(t, 0, 0)
    p = next(cell.iter(HP + "p"))
    width = int(cell.find(HP + "cellSz").get("width")) - fx._margins(cell, t)[0]
    assert txt(p) == title and fx.para_metrics(p, width)[2] == 1
    heads = [k for k in d.kids if re.match(r"\s*\d\.\s", txt(k)) and next(k.iter(HP + "tbl"), None) is None]
    assert len(heads) >= 2
    for q in [p] + heads:                    # 어림한 줄 위치가 남아 있으면 한글이 그 자리에서 줄을 끊는다
        assert len(list(q.iter(HP + "lineseg"))) <= 1, txt(q)
    for q in heads:
        assert fx.para_metrics(q, layout.TEXT_W)[2] == 1, txt(q)
    assert not [w for w in res["warnings"] if "표지" in w]


def test_too_long_title_warns(tmp_path):
    _, res = report(tmp_path, "golf", LONG * 3)
    assert any("표지 대상지명" in w for w in res["warnings"])


def lines(d, tbl):
    fills = {e.get("id"): e for e in d.header.iter(HH + "borderFill")}
    rows, cols = int(tbl.get("rowCnt")), int(tbl.get("colCnt"))
    outer, inner = set(), set()
    for r, c, tc in d.cells(tbl):
        sp = tc.find(HP + "cellSpan")
        r2, c2 = r + int(sp.get("rowSpan")), c + int(sp.get("colSpan"))
        for side, edge in (("left", c == 0), ("right", c2 == cols), ("top", r == 0), ("bottom", r2 == rows)):
            if (side == "bottom" and r2 == 1 and cols > 1) or (side == "top" and r == 1 and cols > 1):
                continue                     # 머리글 아래 겹선
            b = fills[tc.get("borderFillIDRef")].find(f"{HH}{side}Border")
            (outer if edge else inner).add((b.get("type"), b.get("width")))
    return outer, inner


def test_golf_table_lines_are_uniform(tmp_path):
    d, _ = report(tmp_path, "golf", SHORT)
    for tbl in (d.tbl_after("summary_box")[0], d.tbl_containing("국계법")):
        outer, inner = lines(d, tbl)
        assert outer == {("SOLID", "0.4 mm")} and len(inner) == 1, (outer, inner)
