"""하류 유하거리: 가상 지형에서의 추적, 판정 규칙, 위치 색인."""
import math

import numpy as np
import pytest
import shapefile
from shapely.geometry import LineString, Point, box

from eia import gisio
from eia.analysis import flow
from eia.rules import flow_rules
from eia.rules.engine import make_content


def elev_x(xys):
    """동쪽으로 갈수록 낮아지는 지형 (1km 당 5m)."""
    return np.array([200 - x * 0.005 for x, _ in xys])


def run(lines, start, elev=elev_x, max_m=21000):
    net = flow.Network(lines, elev)
    node, off = net.snap(start, 1000)
    return net, net.trace(node, max_m), off


def end_of(t):
    return tuple(round(v) for v in t["coords"][-1])


def test_goes_downhill_regardless_of_drawing_direction():
    for coords in ([(0, 0), (1000, 0), (3000, 0)], [(3000, 0), (1000, 0), (0, 0)]):
        _, t, off = run([(coords, "가상천")], (500, 30))
        assert end_of(t) == (3000, 0)                          # 상류(0)가 아니라 하류로
        assert off == pytest.approx(30) and t["length_m"] == pytest.approx(2500, abs=2)
        assert t["names"][0]["name"] == "가상천"


def test_tributary_joins_main_river_and_does_not_go_upstream():
    """지류(남북)가 본류의 중간 정점에 T자로 만난다 → 합류 후 본류 하류(동쪽)."""
    main = ([(0, 0), (2000, 0), (6000, 0)], "본류")
    trib = ([(2000, 1500), (2000, 0)], "지류")
    elev = lambda xys: np.array([200 - x * 0.005 + y * 0.01 for x, y in xys])
    _, t, _ = run([main, trib], (2000, 1500), elev)
    assert end_of(t) == (6000, 0) and t["length_m"] == pytest.approx(5500, abs=2)
    assert [n["name"] for n in t["names"]] == ["지류", "본류"]


def test_does_not_cross_a_ridge_to_a_lower_basin():
    """선이 능선에서 맞닿아 더 낮은 다른 유역이 있어도 산을 넘지 않는다."""
    def elev(xys):          # x=-2000 능선(300m), 그 서쪽은 훨씬 낮음 / 동쪽 본류는 완만히 내려감
        return np.array([np.interp(x, [-6000, -2000, 0, 5000], [20, 300, 150, 130]) for x, _ in xys])
    lines = [([(0, 0), (5000, 0)], "내 유역"),
             ([(0, 0), (-2000, 0)], "내 발원지"),                 # 능선에서 끝남
             ([(-2000, 0), (-6000, 0)], "다른 유역")]             # 같은 점에서 반대쪽으로 시작
    _, t, _ = run(lines, (0, 0), elev)
    assert end_of(t) == (5000, 0)


@pytest.mark.parametrize("gap, joined", [(25, True), (250, True), (400, False)])
def test_gap_between_lines(gap, joined):
    lines = [([(0, 0), (1000, 0)], "윗물길"), ([(1000 + gap, 0), (3000, 0)], "아랫물길")]
    _, t, _ = run(lines, (0, 0))
    if joined:
        assert end_of(t) == (3000, 0) and t["joins"] == [pytest.approx(gap, abs=1)]
        assert t["length_m"] == pytest.approx(3000, abs=2)
    else:
        assert end_of(t) == (1000, 0) and t["end"] == "no_link"
        assert any("이어갈 물길이 없음" in r for r in flow.review_reasons(0, t))


def test_gap_is_not_joined_to_higher_ground():
    elev = lambda xys: np.array([100.0 if x <= 1000 else 140.0 for x, _ in xys])
    _, t, _ = run([([(0, 0), (1000, 0)], ""), ([(1020, 0), (2000, 0)], "")], (0, 0), elev)
    assert t["joins"] == [] and t["length_m"] <= 1000


def test_stops_at_max_length():
    _, t, _ = run([([(0, 0), (30000, 0)], "긴하천")], (0, 0), max_m=21000)
    assert t["end"] == "limit" and t["length_m"] == pytest.approx(21000)
    assert end_of(t) == (21000, 0) and t["names"][0]["to_m"] == pytest.approx(21000)


def test_zone_distance_includes_approach():
    line = LineString([(0, 0), (10000, 0)])
    parcel = box(-300, -50, -200, 50)
    zones = [("하류구역", box(4000, -100, 5000, 100)), ("벗어난구역", box(4000, 500, 5000, 900))]
    got = flow.zone_distances(line, zones, 200, parcel)
    assert [z["name"] for z in got] == ["하류구역"] and got[0]["flow_m"] == pytest.approx(4180, abs=5)
    assert flow.zone_distances(line, [("저촉", parcel.buffer(10))], 200, parcel)[0]["flow_m"] == 0


def test_intake_relations():
    lines = [([(0, 0), (20000, 0)], "본류")]
    parcel = box(4950, 20, 5050, 120)
    net, main, off = run(lines, (5000, 20))
    down = flow.intake_relation(net, main, (12000, 100), parcel, off, 21000)
    assert down["relation"] == "down" and down["flow_m"] == pytest.approx(7020, abs=5)
    net, main, off = run(lines, (5000, 20))
    up = flow.intake_relation(net, main, (4400, 80), parcel, off, 21000)          # 대상지가 취수장 하류
    assert up["relation"] == "up" and up["flow_m"] == pytest.approx(600, abs=60)
    net, main, off = run(lines, (5000, 20))
    assert flow.intake_relation(net, main, (12000, 5000), parcel, off, 21000)["relation"] == "unknown"


@pytest.mark.parametrize("text", ["36.5, 127.25", "127.25 36.5", " 36.5,127.25 "])
def test_parse_point_either_order(text):
    assert flow.parse_point(text) == (127.25, 36.5)


def test_parse_point_outside_korea():
    with pytest.raises(ValueError):
        flow.parse_point("51.5, 0.1")


# ------------------------------------------------------------------ 판정
def fl(**kw):
    base = {"status": "산정", "length_m": 21000, "review": [], "zones": [], "zones_error": None, "intake": None}
    return dict(base, **kw)


WS = {"name": "가상보호구역", "dist_m": 6000, "inside": False, "radius_m": 30000}


@pytest.mark.parametrize("flow_result, ws, status", [
    (fl(zones=[{"name": "가", "flow_m": 9000}]), WS, "review"),
    (fl(zones=[{"name": "가", "flow_m": 18000}]), WS, "review"),
    (fl(), WS, "clear"),                                                  # 경로 충분 + 사유 없음 + 만나지 않음
    (fl(review=["저지대"]), WS, "unknown"),                                # 경로가 불확실하면 해당없음 아님
    (fl(length_m=7000), WS, "unknown"),                                   # 중간에 끊김
    (fl(zones_error="조회 실패"), WS, "unknown"),
    (fl(length_m=100, review=["끊김"]), dict(WS, dist_m=25000), "clear"),   # 직선거리가 이미 20km 초과
    (fl(length_m=100), dict(WS, dist_m=None), "clear"),
    (fl(length_m=100), {"error": "x"}, "unknown"),
])
def test_judge_zone(flow_result, ws, status):
    assert flow_rules.judge_zone(flow_result, ws)["status"] == status


def test_wide_area_zone_is_flagged():
    j = flow_rules.judge_zone(fl(zones=[{"name": "가", "flow_m": 18000}]), WS)
    assert "광역상수원 해당 여부 확인 필요" in j["text"] and "경로 확인 필요" in j["text"]


def intake(rel, d=None, s=3000, loc="36.5, 127.0"):
    return {"relation": rel, "flow_m": d, "straight_m": s, "location": loc}


@pytest.mark.parametrize("info, review, status", [
    (intake("down", 14000), [], "review"), (intake("down", 17000), [], "clear"),
    (intake("down", 17000), ["저지대"], "unknown"),
    (intake("up", 900, s=500), [], "review"), (intake("up", 2500, s=2000), [], "clear"),
    (intake("none"), [], "clear"), (intake("none"), ["저지대"], "unknown"),
    (intake("unknown"), [], "unknown"), (intake("far", s=40000), ["저지대"], "clear"),
    (intake("error"), [], "unknown"),
])
def test_judge_intake(info, review, status):
    assert flow_rules.judge_intake(fl(intake=info, review=review), "36.5, 127.0", "가상취수장")["status"] == status


def test_intake_location_changed_requires_rerun():
    j = flow_rules.judge_intake(fl(intake=intake("down", 100)), "36.9, 127.9", "가상취수장")
    assert j["status"] == "unknown" and "다시 실행" in j["text"]
    assert flow_rules.judge_intake(fl(), "", "가상취수장") is None


def content(flow_result, manual=None, ws=WS):
    info = {"project_type": "golf", "address": "가상시 가상면 가상리 1", "area_m2": 10000}
    a = {"protect": {"water_source": dict(ws, title="상수원보호구역")}}
    if flow_result is not None:
        a["flow"] = flow_result
    return make_content(info, a, manual or {})


def ws_row(c):
    return next(r["value"] for r in c["check3"] if r["label"].startswith("상수원보호구역이"))


def test_without_flow_keeps_straight_distance_wording():
    for flow_result in (None, {"status": "자료 미확보"}):
        assert ws_row(content(flow_result)) == "검토 필요 (가상보호구역 직선거리 약 6.0km, 유하거리 확인 필요)"
    assert content(None, {"intake_dist_m": 20000})["golf2"]["1"][0] == "∘ 검토 필요(유하거리 확인)"


def test_flow_wording_reaches_report():
    c = content(fl(zones=[{"name": "가상보호구역", "flow_m": 8200}]))
    assert "하류방향 유하거리 약 8.2km" in ws_row(c)
    assert c["golf2"]["1"][0] == "∘ 검토 필요(유하거리 확인)"
    assert "하류 유하거리 약 8.2km" in next(r["text"] for r in c["summary_table"] if r["label"] == "상수원보호구역")
    c = content(fl(review=["저지대"]))
    assert ws_row(c).startswith("확인 필요") and c["golf2"]["1"][0] == "∘ 확인 필요(유하거리)"


# ------------------------------------------------------------------ 큰 shp 위치 색인
@pytest.mark.parametrize("block", [150, 1000, 1 << 20])
def test_record_bounds_matches_shapes(tmp_path, block):
    base = str(tmp_path / "l")
    rng = np.random.default_rng(1)
    expected = []
    with shapefile.Writer(base, shapeType=shapefile.POLYLINE) as w:
        w.field("n", "N")
        for i in range(300):
            if i % 41 == 7 or i == 299:                 # 빈 도형 (마지막 포함)
                w.null()
                expected.append(None)
            else:
                pts = rng.uniform(0, 1000, (int(rng.integers(2, 6)), 2)).tolist()
                w.line([pts])
                a = np.array(pts)
                expected.append((*a.min(0), *a.max(0)))
            w.record(i)
    got = gisio.build_record_bounds(base + ".shp", block=block)
    assert len(got) == len(expected)
    for g, e in zip(got, expected):
        if e is None:
            assert all(math.isnan(v) for v in g)
        else:
            assert g == pytest.approx(e)
