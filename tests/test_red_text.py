"""'확인 필요' 구절 붉은 글씨 테스트."""
import zipfile

import pytest
from lxml import etree

from eia import config
from eia.hwpx.builder import HH, HP, HwpxReport, txt


@pytest.fixture
def doc():
    tpl = config.template_path("general")
    if not tpl.exists():
        pytest.skip("양식 없음")
    return HwpxReport(tpl)


def _runs(d, p):
    colors = {e.get("id"): (e.get("textColor") or "#000000").upper() for e in d.header.iter(HH + "charPr")}
    return [(r.findtext(HP + "t"), colors[r.get("charPrIDRef")]) for r in p.findall(HP + "run")]


def test_phrase_red_rest_black(doc, tmp_path):
    t = doc.tbl_containing("위 치")
    p = doc.cell(t, 1, 1).find(".//" + HP + "p")
    doc.set_p_text(p, "해당없음 (저수지·호소 약 720m 이격, 유효저수량 확인 필요)")
    doc.colorize(p)
    runs = _runs(doc, p)
    assert "".join(s for s, _ in runs) == "해당없음 (저수지·호소 약 720m 이격, 유효저수량 확인 필요)"
    assert ("유효저수량 확인 필요", "#FF0000") in runs
    assert all(c == "#000000" for s, c in runs if "확인" not in s)


def test_no_phrase_all_black(doc):
    t = doc.tbl_containing("위 치")
    p = doc.cell(t, 1, 1).find(".//" + HP + "p")
    doc.set_p_text(p, "해당없음")
    doc.colorize(p)
    assert _runs(doc, p) == [("해당없음", "#000000")]


def test_saved_header_has_red(doc, tmp_path):
    t = doc.tbl_containing("위 치")
    p = doc.cell(t, 1, 1).find(".//" + HP + "p")
    doc.set_p_text(p, "확인 필요 (취수시설 위치 자료 미확보)")
    out = doc.save(tmp_path / "r.hwpx")
    z = zipfile.ZipFile(out["path"])
    hdr = etree.fromstring(z.read("Contents/header.xml"))
    props = next(hdr.iter(HH + "charProperties"))
    assert int(props.get("itemCnt")) == len(props.findall(HH + "charPr"))
    sec = etree.fromstring(z.read("Contents/section0.xml"))
    assert "확인 필요" in txt(sec)
