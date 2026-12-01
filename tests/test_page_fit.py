"""쪽 맞춤: 줄간격 120%·장평 85% 하한, 표지 빈 줄 삭제 (NAS 양식 사용, 한글 불필요)."""
import pytest

from eia import config, layout
from eia.hwpx import builder, fit
from eia.hwpx.builder import HH, HP, HwpxReport


def _report(ptype="general"):
    tpl = config.template_path(ptype)
    if not tpl.exists():
        pytest.skip(f"양식 없음: {tpl}")
    return HwpxReport(tpl)


def _used_styles(d, tbl):
    fx = fit.Fitter(d)
    spacing = [fx.para_style(p.get("paraPrIDRef"))["spacing"] for p in tbl.iter(HP + "p")]
    heights, ratios = [], []
    for run in tbl.iter(HP + "run"):
        cp = d._charprs[run.get("charPrIDRef")]
        heights.append(int(cp.get("height")))
        ratios.append(int(cp.find(HH + "ratio").get("hangul")))
    return spacing, ratios, heights


def test_compression_stops_at_limits():
    d = _report()
    tbl, _ = d.tbl_after("check2")
    _, _, before = _used_styles(d, tbl)
    fx = fit.Fitter(d)
    cap = fit.RATIO_STEPS[-1]
    assert cap == (120, 85)
    fx.apply(tbl, cap, fx.natural_rows(tbl, cap))
    spacing, ratios, after = _used_styles(d, tbl)
    assert max(spacing) <= 120 and min(spacing) >= 100
    assert max(ratios) <= 85 and min(ratios) >= 85
    assert after == before                                  # 글자 크기는 바꾸지 않음


def test_tighter_steps_are_shorter_and_impossible_fit_changes_nothing():
    d = _report()
    tbl, j = d.tbl_after("check2")
    fx = fit.Fitter(d)
    heights = [sum(fx.natural_rows(tbl, c)) for c in fit.SPACING_STEPS + fit.RATIO_STEPS]
    assert heights == sorted(heights, reverse=True)
    before = [p.get("paraPrIDRef") for p in tbl.iter(HP + "p")]
    too_many = [d.kids[j]] + [d.kids[j - 1]] * 200          # 어떤 단계로도 한 쪽에 안 들어가는 묶음
    assert fx.fit_group(too_many, [tbl], fit.SPACING_STEPS) is None
    assert [p.get("paraPrIDRef") for p in tbl.iter(HP + "p")] == before


def test_long_cover_title_removes_blank_lines(tmp_path):
    d = _report()
    blanks = lambda: sum(d._is_blank(k) for k in list(d.root)[:9])
    n0 = blanks()
    t = d.title_table()
    fx = fit.Fitter(d)
    d.cover_base = (t, int(t.find(HP + "sz").get("height")), sum(fx.natural_rows(t)))
    first = d.cell(t, 0, 0).find(".//" + HP + "p")
    d.set_p_text(first, "아주 긴 대상지 주소 시험 문구 " * 5)
    d.fit_cover(fx)
    assert blanks() < n0
    assert not [w for w in d.warnings if "표지" in w]


@pytest.mark.parametrize("ptype", ["general", "golf", "solar"])
def test_summary_page_fits_template(ptype, tmp_path):
    tpl = config.template_path(ptype)
    if not tpl.exists():
        pytest.skip(f"양식 없음: {tpl}")
    d = HwpxReport(tpl)
    d.summary_tables = [d.tbl_containing("위 치"), d.summary_ox_table()]
    d.summary_tables.append(d.tbl_after("summary_box")[0] if ptype == "golf" else d.tbl_containing("검토결과"))
    d.fit_summary(fit.Fitter(d))
    assert not d.warnings, d.warnings
    assert layout.BODY_H > 0 and builder.PROFILES[ptype]
