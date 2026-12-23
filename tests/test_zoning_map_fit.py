"""용도지역도: 지역지구 줄 수에 따라 칸 높이가 달라져도 지도가 잘리지 않아야 한다."""
import pytest
from PIL import Image
from shapely.geometry import box

from eia import config, layout
from eia.hwpx import build
from eia.hwpx.builder import HP, HwpxReport
from eia.maps import layers
from eia.rules import make_content


def run(tmp_path, rows, redraw):
    tpl = config.template_path("golf")
    if not tpl.exists():
        pytest.skip("양식 없음")
    c = make_content({"address": "테스트도 테스트군 테스트면 테스트리 산1-1", "area_m2": 100000,
                      "zoning": "보전관리지역", "date": "2026. 1", "project_type": "golf"}, {})
    c["zoning"] = {"national": ["○ 농림지역"], "other": [f"○ 테스트지구{i}<테스트법>" for i in range(rows)]}
    src = tmp_path / "zoning.jpg"
    Image.new("RGB", (1700, round(1700 / layout.ZONING_ASPECT)), "white").save(src)
    res = build(tpl, c, {"zoning": str(src)}, tmp_path / "o.hwpx", "golf", redraw)
    d = HwpxReport(tmp_path / "o.hwpx")
    pic = next(d.tbl_containing("국계법").iter(HP + "pic"))
    clip, dim = pic.find(HP + "imgClip"), pic.find(HP + "imgDim")
    kept = [(int(clip.get(b)) - int(clip.get(a))) / int(dim.get(n))
            for a, b, n in (("left", "right", "dimwidth"), ("top", "bottom", "dimheight"))]
    return min(kept), res


def test_map_is_redrawn_to_box_ratio(tmp_path):
    asked = []

    def redraw(aspect):
        asked.append(aspect)
        p = tmp_path / "new.jpg"
        Image.new("RGB", (1700, round(1700 / aspect)), "white").save(p)
        return str(p)

    kept, _ = run(tmp_path, 20, redraw)
    assert len(asked) == 1 and asked[0] > layout.ZONING_ASPECT and kept > 0.99
    asked.clear()
    kept, _ = run(tmp_path, 2, redraw)
    assert not asked and kept > 0.98                     # 칸이 기본 크기면 다시 그리지 않는다


def test_redraw_failure_keeps_old_map_and_warns(tmp_path):
    def redraw(aspect):
        raise RuntimeError("서버 응답 없음")

    kept, res = run(tmp_path, 20, redraw)
    assert kept < 0.95 and any("다시 그리지 못해" in w for w in res["warnings"])


def test_flat_map_still_shows_whole_site(tmp_path):
    ctx = layers.Ctx(box(127.0, 37.0, 127.01, 37.02), {}, tmp_path)
    b = ctx.p5186.bounds
    assert layers.fit_width(ctx, 3000, 3.5) / 3.5 > b[3] - b[1]
    # 무게중심이 한쪽으로 치우친 대상지도 위아래가 모두 보여야 한다
    skew = layers.Ctx(box(127.0, 37.0, 127.01, 37.005).union(box(127.0, 37.0, 127.001, 37.02)), {}, tmp_path)
    half = layers.fit_width(skew, 1000, 3.5) / 3.5 / 2
    assert skew.p5186.centroid.y + half > skew.p5186.bounds[3]
    assert layers.fit_width(ctx, 90000, 1.4) == 90000
