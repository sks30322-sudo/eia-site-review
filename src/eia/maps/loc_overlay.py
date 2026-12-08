"""위치도 주제도 덧그리기 (V-World 'Hybrid' 글자 타일 대신).

Hybrid 타일에는 등산로(선·소요시간 글자)가 그림에 박혀 있어 따로 뺄 수 없다. 그래서 위성사진 위에
필요한 것만 직접 그린다: 하천·저수지(NAS), 주요 도로·산업단지·읍면/리 이름(V-World 데이터 API).
자료를 못 받으면 그 항목만 빼고 그린다(도면 작성은 계속).
"""
from __future__ import annotations

import math

from shapely.geometry import box
from shapely.ops import linemerge, polylabel, unary_union

from .. import config, gisio
from .base import DARK, to_web

ROADS = {                                    # 등급: (선 색, 선 굵기, 이름 표기)
    "고속국도": ("#ff8f00", 3.4, True),
    "도시고속도로": ("#ff8f00", 3.0, True),
    "일반국도": ("#ffd54f", 2.6, True),
    "특별·광역시도": ("#fff176", 2.2, True),
    "국가지원지방도": ("#fff59d", 2.0, True),
    "지방도": ("#fff59d", 1.8, True),
}
RIVER = "#64d2ff"
LAKE = "#29b6f6"
DANJI_TEXT = "#ffd1f5"


def web_of_4326(g):
    return gisio.reproject(g, "EPSG:4326", "EPSG:3857")


def label_point(poly, avoid=None):
    """보이는 도형 안쪽 가운데(가장 안쪽 점). avoid 와 겹치는 곳은 피한다."""
    if poly is None or poly.is_empty:
        return None
    area = poly.difference(avoid) if avoid is not None and not avoid.is_empty else poly
    if area.is_empty:
        area = poly
    parts = [p for p in getattr(area, "geoms", [area]) if p.geom_type == "Polygon"]
    if not parts:
        return area.representative_point()
    big = max(parts, key=lambda p: p.area)
    try:
        return polylabel(big, tolerance=max(math.sqrt(big.area) / 200, 1.0))
    except Exception:
        return big.representative_point()


class Labeler:
    """글자끼리·막힌 영역과 겹치면 그 글자는 생략."""

    def __init__(self, cv, blocked_px):
        self.cv = cv
        self.boxes = list(blocked_px)

    def put(self, x, y, text, rotation=0, **kw):
        if not self.cv.contains(x, y):
            return None
        t = self.cv.ax.text(x, y, text, ha="center", va="center", rotation=rotation, rotation_mode="anchor",
                            path_effects=DARK, zorder=26, **kw)
        bb = t.get_window_extent(self.cv._renderer())
        r = (bb.x0 - 4, bb.y0 - 4, bb.x1 + 4, bb.y1 + 4)
        W, H = self.cv.fig.bbox.width, self.cv.fig.bbox.height
        if r[0] < 0 or r[1] < 0 or r[2] > W or r[3] > H or any(self.cv._overlap(r, b) for b in self.boxes):
            t.remove()
            return None
        t._fixed = True
        self.boxes.append(r)
        return t


def _vw(data, view4326):
    from .. import vworld
    x0, y0, x1, y1 = view4326.bounds
    try:
        return vworld.get_features(data, f"BOX({x0},{y0},{x1},{y1})")
    except Exception:
        return []


def draw(ctx, cv, blocked_px):
    """위치도에 주제도를 그리고 이름표를 단다. blocked_px: 글자를 두면 안 되는 화면 영역 목록."""
    from shapely.geometry import shape
    xmin, xmax, ymin, ymax = cv.extent
    view = box(xmin, ymin, xmax, ymax)
    view4326 = gisio.reproject(view, "EPSG:3857", "EPSG:4326")
    radius = max(xmax - xmin, ymax - ymin) * cv.k * 0.75
    lab = Labeler(cv, blocked_px)
    pending = []          # (우선순위, 함수) — 선·면을 먼저 다 그린 뒤 중요한 이름부터 단다

    # ---- 하천 수면 + 이름 있는 하천중심선
    try:
        for f in gisio.load_layer(config.layer("river_surface"), ctx.p5186, radius):
            g = to_web(f.geom)
            if g.intersects(view):
                cv.draw(g.intersection(view), facecolor=RIVER, edgecolor=RIVER, linewidth=0.6, alpha=0.45, zorder=3)
    except Exception:
        pass
    try:
        scfg = config.layer("stream_line")
        lines = {}
        for path in config.gis_files(scfg["globs"]):
            for f in gisio.load_near(path, ctx.p5186, radius, scfg.get("enc")):
                nm = str(f.get(scfg.get("name", "NAME")) or "").strip()
                if not nm:
                    continue
                g = to_web(f.geom).intersection(view)
                if not g.is_empty:
                    lines.setdefault(nm, []).append(g)
        for nm, gs in lines.items():
            u = unary_union(gs)
            cv.draw(u, color=RIVER, linewidth=1.6, alpha=0.9, zorder=4)
            pending.append((3, lambda u=u, nm=nm: _line_label(lab, u, nm, color="#b3ecff", fontsize=11, style="italic")))
    except Exception:
        pass

    # ---- 저수지·호소(이름 있는 것)
    try:
        lcfg = config.layer("lake")
        for path in config.lake_files():
            for f in gisio.load_near(path, ctx.p5186, radius, lcfg.get("enc")):
                nm = str(f.get(lcfg.get("name", "NAME")) or "").strip()
                g = to_web(f.geom)
                if not nm or not g.intersects(view):
                    continue
                vis = g.intersection(view)
                cv.draw(vis, facecolor=LAKE, edgecolor="#0277bd", linewidth=1.0, alpha=0.55, zorder=5)
                pending.append((2, lambda vis=vis, nm=nm: _poly_label(lab, vis, nm, color="#b3ecff", fontsize=11)))
    except Exception:
        pass

    # ---- 주요 도로 (시·군도 제외)
    by_name = {}
    for ft in _vw("LT_L_MOCTLINK", view4326):
        p = ft["properties"]
        rank = p.get("rd_rank_h")
        if rank not in ROADS:
            continue
        g = web_of_4326(shape(ft["geometry"])).intersection(view)
        if g.is_empty:
            continue
        by_name.setdefault((rank, p.get("road_name") or ""), []).append(g)
    order = list(ROADS)
    for (rank, nm), gs in sorted(by_name.items(), key=lambda kv: -order.index(kv[0][0])):
        color, lw, named = ROADS[rank]
        u = unary_union(gs)
        cv.draw(u, color="#333333", linewidth=lw + 1.6, zorder=6)
        cv.draw(u, color=color, linewidth=lw, zorder=7)
        if named and nm:
            pr = 4 if rank in ("고속국도", "도시고속도로", "일반국도") else 5
            pending.append((pr, lambda u=u, nm=nm, color=color: _line_label(lab, u, nm, color=color, fontsize=10.5)))

    # ---- 산업단지 (경계는 그리지 않고 이름만)
    for ft in _vw("LT_C_DAMDAN", view4326):
        p = ft["properties"]
        g = web_of_4326(shape(ft["geometry"])).buffer(0).intersection(view)
        if g.is_empty:
            continue
        name, cat = (p.get("dan_name") or "").strip(), (p.get("cat_nam") or "").strip()
        text = name if not cat or cat in name else f"{name}\n{cat}"
        if text:
            pending.append((1, lambda g=g, text=text: _poly_label(lab, g, text, color=DANJI_TEXT, fontsize=12,
                                                                fontweight="bold")))

    # ---- 읍·면 / 리 이름 (경계는 그리지 않고 이름만)
    for ft in _vw("LT_C_ADEMD_INFO", view4326):
        g = web_of_4326(shape(ft["geometry"])).buffer(0).intersection(view)
        nm = ft["properties"].get("emd_kor_nm")
        if nm and g.area > view.area * 0.02:
            pending.append((0, lambda g=g, nm=nm: _poly_label(lab, g, nm, color="white", fontsize=16, fontweight="bold")))
    for ft in _vw("LT_C_ADRI_INFO", view4326):
        g = web_of_4326(shape(ft["geometry"])).buffer(0).intersection(view)
        nm = ft["properties"].get("li_kor_nm")
        if nm and g.area > view.area * 0.004:
            pending.append((6, lambda g=g, nm=nm: _poly_label(lab, g, nm, color="#f5f5f5", fontsize=11)))

    for _, fn in sorted(pending, key=lambda x: x[0]):
        try:
            fn()
        except Exception:
            pass


def _poly_label(lab, g, text, **kw):
    pt = label_point(g)
    if pt is not None:
        lab.put(pt.x, pt.y, text, **kw)


def _line_label(lab, g, text, **kw):
    """가장 긴 선 조각의 가운데에 선 방향으로 (거꾸로 서지 않게)."""
    merged = linemerge(g) if g.geom_type == "MultiLineString" else g
    parts = [p for p in getattr(merged, "geoms", [merged]) if p.geom_type == "LineString"]
    if not parts:
        return
    ln = max(parts, key=lambda p: p.length)
    for frac in (0.5, 0.3, 0.7):
        a, b = ln.interpolate(frac - 0.02, normalized=True), ln.interpolate(frac + 0.02, normalized=True)
        ang = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
        if ang > 90:
            ang -= 180
        elif ang < -90:
            ang += 180
        m = ln.interpolate(frac, normalized=True)
        if lab.put(m.x, m.y, text, rotation=ang, **kw) is not None:
            return
