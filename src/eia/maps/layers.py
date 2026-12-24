"""지도 8종 (runmaps1~4 파라미터화). 라벨은 분석 결과(analysis dict)에서 만든다."""
from __future__ import annotations

import math

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from shapely.geometry import box
from shapely.ops import unary_union

from .. import config, gisio
from ..rules.engine import lake_dist
from ..parcel import to_work
from .base import DARK, HALO, WEB, MapCanvas, draw_parcel, to_web
from .loc_overlay import label_point

MAP_TITLES = {
    "loc": "대상지 위치도",
    "eco": "생태자연도",
    "forest_type": "임상도(수종)",
    "forest_age": "임상도(영급)",
    "ridge": "산줄기",
    "slope": "경사도",
    "basin": "수질오염총량 단위유역",
    "water": "주변 수계",
    "census": "겨울철 조류 동시센서스",
    "landslide": "산사태위험지도",
    "zoning": "용도지역 현황",
}
# 종횡비·기본 폭(m)·배경 — SKILL.md 규격
SPEC = {
    "loc": dict(aspect=0.739, width_m=6200, layer="Satellite", alpha=1.0),
    "eco": dict(aspect=0.78, width_m=2400, layer="Base", alpha=1.0),
    "forest_type": dict(aspect=1.75, width_m=2400, layer="Base", alpha=0.5),
    "forest_age": dict(aspect=1.75, width_m=2400, layer="Base", alpha=0.5),
    "ridge": dict(aspect=1.75, width_m=4000, layer="Base", alpha=0.8),
    "slope": dict(aspect=1.75, width_m=2400, layer="Base", alpha=0.5),
    "basin": dict(aspect=1.75, width_m=7000, layer="Base", alpha=0.8),
    "water": dict(aspect=1.75, width_m=6000, layer="Base", alpha=0.8),
    "census": dict(aspect=1.75, width_m=9000, layer="Base", alpha=0.8),
    "landslide": dict(aspect=1.75, width_m=3000, layer="Base", alpha=0.6),
    "zoning": dict(aspect=1.38, width_m=3000, layer="Base", alpha=1.0),
}
MAPS = list(MAP_TITLES)
# 도면 그리는 방식이 바뀌면 올린다. 이보다 낮은 번호로 그린 도면은 hwpx 만들 때 자동으로 다시 그린다.
# 2: 대상지 채움 제거·위치도 확대상자/주제도·산줄기 이격 화살표·5영급 표기 (v1.0.11)
# 3: 범례·방위표를 위아래 가장자리에서 안쪽으로 이동 (hwpx에서 잘리지 않게)
MAP_STYLE = 3         # 용도지역도 추가(번호는 그대로: 옛 도면은 그대로 쓰고, 새 도면만 추가됨)
# 지도 비율 = 검토서 그림 상자 비율 (생태자연도 한 쪽, 그 외 한 쪽 2개) — eia.layout
from .. import layout as _layout  # noqa: E402

for _k in SPEC:
    SPEC[_k]["aspect"] = _layout.aspect(_k)
SPEC["zoning"]["aspect"] = _layout.ZONING_ASPECT
# 사업 유형별 지도 (작성예시 구성)
TYPE_MAPS = {
    "golf": ["loc", "zoning", "eco", "forest_type", "forest_age", "ridge", "slope", "basin", "water"],
    "general": ["loc", "zoning", "eco", "forest_type", "forest_age", "ridge", "slope", "basin", "water"],
    "solar": ["zoning", "eco", "forest_age", "landslide", "ridge", "census", "slope"],
}


def maps_for(ptype: str) -> list[str]:
    return TYPE_MAPS.get(ptype, TYPE_MAPS["golf"])


@dataclass
class Ctx:
    p4326: object
    analysis: dict
    out_dir: Path
    opts: dict | None = None

    def __post_init__(self):
        self.p5186 = to_work(self.p4326)
        self.pweb = to_web(self.p5186)
        self.lat = self.p4326.centroid.y
        c = self.pweb.centroid
        self.center = (c.x, c.y)
        # 대상지 크기에 맞춰 최소 폭 확보
        b = self.p5186.bounds
        self.size_m = max(b[2] - b[0], b[3] - b[1])


def draw_flow_check(parcel4326, flow: dict, out) -> str:
    """하류 유하경로 확인용 지도 (검토서에는 넣지 않는다)."""
    from shapely.geometry import LineString, Point, shape
    to_web = lambda g: gisio.reproject(g, "EPSG:4326", "EPSG:3857")
    line = to_web(LineString(flow["path"]))
    site = to_web(parcel4326 if hasattr(parcel4326, "geom_type") else shape(parcel4326))
    origin = to_web(Point(flow["origin"]))
    intake = flow.get("intake") or {}
    marks = [to_web(Point(intake["lonlat"]))] if intake.get("lonlat") and intake.get("relation") != "far" else []
    from ..rules.flow_rules import auto_hits
    found = auto_hits((flow.get("intake_auto") or {}).get("items") or [])
    auto_marks = [to_web(Point(i["lonlat"])) for i in found]
    x0, y0, x1, y1 = unary_union([line, site, *marks, *auto_marks]).bounds
    lat = flow["origin"][1]
    k, aspect = math.cos(math.radians(lat)), 1.4
    width = max(x1 - x0, (y1 - y0) * aspect) * 1.18 * k
    cv = MapCanvas(((x0 + x1) / 2, (y0 + y1) / 2), max(width, 2000), aspect, "Base", 0.85, lat=lat)
    cv.draw(line, color="white", linewidth=6, zorder=7)
    cv.draw(line, color="#d50000", linewidth=3, zorder=8)
    draw_parcel(cv, site)
    cv.ax.plot(origin.x, origin.y, "^", color="#1b5e20", ms=11, zorder=25)
    total_web = line.length
    length = flow.get("length_m") or 1
    river = max(length - flow.get("approach_m", 0), 1)
    for km_mark in range(5, int(length // 1000) + 1, 5):
        p = line.interpolate(max(km_mark * 1000 - flow.get("approach_m", 0), 0) / river * total_web)
        cv.ax.plot(p.x, p.y, "o", color="black", ms=5, zorder=26)
        cv.ax.text(p.x, p.y, f" {km_mark}km", fontsize=11, fontweight="bold", zorder=27, path_effects=HALO)
    for n in flow.get("names") or []:
        mid = ((n["from_m"] + n["to_m"]) / 2 - flow.get("approach_m", 0)) / river
        p = line.interpolate(min(max(mid, 0), 1) * total_web)
        cv.ax.text(p.x, p.y, n["name"], fontsize=12, color="#0d1b5e", fontweight="bold", zorder=28,
                   ha="center", bbox=dict(fc="white", ec="#0d1b5e", alpha=0.85, pad=1.5))
    legend = [Line2D([0], [0], color="#d50000", lw=3, label="하류 유하경로(자동 산정)"),
              Line2D([0], [0], marker="^", color="#1b5e20", lw=0, ms=10, label="배수 시작점"),
              Patch(fc="none", ec="#e60000", lw=2, label="대상지")]
    for p in marks:
        cv.ax.plot(p.x, p.y, "s", color="#6a1b9a", ms=11, zorder=29)
        legend.append(Line2D([0], [0], marker="s", color="#6a1b9a", lw=0, ms=10, label="취수장(입력 위치)"))
    for p in auto_marks:
        cv.ax.plot(p.x, p.y, "D", color="#ef6c00", mec="white", ms=10, zorder=29)
    if auto_marks:
        legend.append(Line2D([0], [0], marker="D", color="#ef6c00", lw=0, ms=9, label="취·정수장(주소 필지 중심)"))
    cv.decorate(legend=legend)
    return cv.save(str(out))


def parse_percent(text) -> float | None:
    """'설명상자 이동(%)' 입력 → 지도 폭·높이 대비 비율. 빈칸은 None(자동 배치), 잘못된 값은 ValueError."""
    s = str(text or "").strip().rstrip("%").strip().replace("−", "-")
    if not s:
        return None
    v = float(s)
    if not -100 <= v <= 100:           # nan·inf 도 여기서 걸러진다
        raise ValueError(text)
    return v / 100


def format_percent(ratio) -> str:
    return "" if ratio is None else f"{round(ratio * 100, 4):g}"


# 기본 폭 = max(SPEC 폭, 대상지 크기 × 배수)
WIDTH_MULT = {"loc": 3.0, "eco": 1.6, "ridge": 2.1, "basin": 3, "water": 3, "census": 4,
              "forest_type": 1.3, "forest_age": 1.3, "slope": 1.3, "zoning": 2.2}
# 예전 버전의 기본 폭(폭, 배수). 이 값 그대로 저장된 프로젝트는 '직접 바꾸지 않은 것'으로 보고 새 기본 폭을 쓴다.
OLD_DEFAULTS = {"basin": [(14000, 6), (9000, 4)], "ridge": [(5000, 2.6)],
                "slope": [(3000, 1.6)], "forest_type": [(3000, 1.6)], "forest_age": [(3000, 1.6)]}


def default_settings(ctx: Ctx | None = None) -> dict:
    out = {}
    for k, s in SPEC.items():
        w = s["width_m"]
        if ctx is not None:
            mult = WIDTH_MULT.get(k, 1.6)
            w = max(w, round(ctx.size_m * mult, -2))
        out[k] = {"width_m": w, "shift_x": 0, "shift_y": 0, "callout_dx": None, "callout_dy": None}
    return out


def _canvas(ctx: Ctx, key: str, st: dict, aspect: float | None = None) -> MapCanvas:
    s = SPEC[key]
    k = np.cos(np.radians(ctx.lat))
    c = (ctx.center[0] + st.get("shift_x", 0) / k, ctx.center[1] + st.get("shift_y", 0) / k)
    return MapCanvas(c, st["width_m"], aspect or s["aspect"], s["layer"], s["alpha"], lat=ctx.lat,
                     overlay=None)      # 위치도 글자·도로는 loc_overlay 가 직접 그림(Hybrid 타일엔 등산로가 박혀 있음)


def _radius(cv: MapCanvas, ctx: Ctx):
    xmin, xmax, ymin, ymax = cv.extent
    return max(xmax - xmin, ymax - ymin) * cv.k * 0.75


def _ebox(cv):
    return box(cv.extent[0], cv.extent[2], cv.extent[1], cv.extent[3])


def _dist_txt(m):
    if m is None:
        return "-"
    return f"약 {m / 1000:.1f}km" if m >= 1000 else f"약 {round(m, -1):.0f}m"


# ------------------------------------------------------------------ 위치도
INSET_RECT = (0.605, 0.035, 0.365, 0.235)      # 위치도 확대 상자 (x, y, 폭, 높이) 도면 비율


def map_loc(ctx: Ctx, st: dict, cv: MapCanvas):
    from ..analysis import basin as basin_mod
    from ..analysis import ridge as ridge_mod
    from . import loc_overlay
    a = ctx.analysis
    eb = _ebox(cv)
    ax = cv.ax
    rect = INSET_RECT
    xmin, xmax, ymin, ymax = cv.extent
    W, H = xmax - xmin, ymax - ymin
    # 글자를 두지 않을 곳(데이터 좌표): 확대 상자+그 위 범례, 방위표, 축척, 대상지 주변
    inset_area = box(xmin + W * (rect[0] - 0.02), ymin, xmax, ymin + H * (rect[1] + rect[3] + 0.075))
    keep_out = unary_union([inset_area,
                            box(xmax - W * 0.10, ymax - H * 0.13, xmax, ymax),
                            box(xmin, ymin, xmin + W * 0.30, ymin + H * 0.09),
                            ctx.pweb.buffer(max(ctx.size_m, 200) / cv.k * 0.6)])
    px = [cv._data_rect(*g.bounds) for g in getattr(keep_out, "geoms", [keep_out])]

    feats, cfg = ridge_mod.load(ctx.p5186, _radius(cv, ctx))
    crossing = {e["name"] for e in (a.get("ridge", {}).get("crossing") or [])}
    for f in feats:
        if not crossing or ridge_mod.clean(gisio.name_of(f, cfg["name"])) not in crossing:
            continue            # 위치도에는 종합표 'O' 항목(저촉 산줄기)만 표기
        g = to_web(f.geom)
        if g.intersects(eb):
            cv.draw(g, color="white", linewidth=6.5, zorder=9)
            cv.draw(g, color="#ff2fd0", linewidth=3.8, zorder=10)
    main = (a.get("basin") or {}).get("main")
    main_geom = None
    if main:
        for h in basin_mod.load_basins(ctx.p5186, 0):
            if h["name"] == main["name"]:
                main_geom = to_web(h["_f"].geom)
                b = main_geom.boundary
                cv.draw(b, color="black", linewidth=2.4, zorder=11)
                cv.draw(b, color="#ffe600", linewidth=1.3, zorder=12, linestyle=(0, (5, 3)))
                break
    draw_parcel(cv, ctx.pweb)
    if crossing:
        e = a["ridge"]["crossing"][0]
        x, y = cv.rel(0.04, 0.70)
        t = ax.text(x, y, f"{e['name']}\n(대상지 통과 약 {e['cross_m']:,}m)", fontsize=15, fontweight="bold",
                    color="#ff2fd0", zorder=40, path_effects=HALO, va="center")
        t._fixed = True
        px.append(cv._text_box(t))
    if main:
        # 보이는 해당 단위유역의 가운데(대상지·확대 상자와 겹치지 않게)
        vis = main_geom.intersection(eb) if main_geom is not None else eb
        pt = loc_overlay.label_point(vis, keep_out) or vis.representative_point()
        t = ax.text(pt.x, pt.y, f"수질오염총량\n“{main['name']}” 단위유역\n({main['label']})", fontsize=14,
                    fontweight="bold", color="#ffe600", zorder=40, path_effects=DARK, ha="center", va="center")
        t._fixed = True
        px.append(cv._text_box(t))
    loc_overlay.draw(ctx, cv, px)
    # 우측 하단: 대상지 확대 상자, 그 바로 위에 범례(대상지만)
    cv.inset(ctx.pweb, rect)
    cv.decorate(scale_m=1000, legend=[Patch(fc="none", ec="#e60000", lw=2, label="대상지")],
                legend_kw=dict(loc="lower right", bbox_to_anchor=(rect[0] + rect[2], rect[1] + rect[3] + 0.006),
                               borderaxespad=0, framealpha=1.0, edgecolor="black", fancybox=False))


# ------------------------------------------------------------------ 생태자연도
def map_eco(ctx: Ctx, st: dict, cv: MapCanvas):
    from ..analysis import eco as eco_mod
    import matplotlib as mpl
    col = {"1": "#004d1a", "2": "#6fd152", "3": "#ffffff", "9": "#ff8c00"}   # 9 = 별도관리지역(주황 빗금)
    grp = eco_mod.load_grades(ctx.p5186, _radius(cv, ctx))
    for k in ("3", "2", "1"):
        if not grp.get(k):
            continue
        u = to_web(unary_union([g.buffer(0) for g in grp[k]]))
        cv.draw(u, facecolor=col[k], edgecolor="#222222", linewidth=1.0, alpha=0.92 if k != "3" else 0.0, zorder=5)
    if grp.get("9"):
        mpl.rcParams["hatch.linewidth"] = 1.6        # 저장 시점에 읽히므로 지도마다 다시 지정
        u = to_web(unary_union([g.buffer(0) for g in grp["9"]]))
        cv.draw(u, facecolor="none", edgecolor=col["9"], hatch="///", linewidth=1.6, zorder=6)
    draw_parcel(cv, ctx.pweb)
    h = [Patch(fc=col["1"], ec="black", label="1등급"), Patch(fc=col["2"], ec="black", label="2등급"),
         Patch(fc="white", ec="black", label="3등급"), Patch(fc="white", ec=col["9"], hatch="///", lw=1.6, label="별도관리지역"),
         Patch(fc="none", ec="#e60000", lw=2, label="대상지")]
    leg = cv.decorate(legend=h, legend_title="생태자연도",
                      legend_kw=dict(fontsize=13, title_fontsize=14, framealpha=1.0, edgecolor="black",
                                     fancybox=False, borderpad=0.8, handlelength=2.4,
                                     prop={"weight": "bold", "size": 13}))
    leg.get_title().set_fontweight("bold")


# ------------------------------------------------------------------ 임상도
FT_COL = {"활엽수림": "#66bb6a", "침엽수림": "#1b5e20", "혼효림": "#aed581", "무립목지/비산림": "#e0e0e0"}
AG_COL = {"1영급": "#fff9c4", "2영급": "#fff176", "3영급": "#ffd54f", "4영급": "#ffa726", "5영급": "#ef6c00",
          "6영급": "#bf360c", "7영급": "#8d2a0b", "8영급": "#6d1f08", "9영급": "#4e1505", "무립목지/비산림": "#e0e0e0"}


def _forest(ctx, cv, field, colors, label_keys=()):
    from ..analysis import forest as fr
    eb = _ebox(cv)
    present = set()
    marks = []
    for g, a in fr.load(ctx.p5186):
        k = a.get(field) or fr.NONFOREST
        gw = to_web(g)
        if not gw.intersects(eb):
            continue
        present.add(k)
        cv.draw(gw, facecolor=colors.get(k, "#cccccc"), edgecolor="#555555", linewidth=0.3, alpha=0.65, zorder=5)
        if k in label_keys:
            marks.append((k, gw.intersection(eb)))
    if marks:            # 지정 영급 도면 표기: 작은 조각은 빼고, 가까운 이름표는 하나만
        min_area = eb.area * 0.006
        min_gap = (cv.extent[1] - cv.extent[0]) * 0.11
        placed = []
        merged = []
        for k in label_keys:          # 맞닿은 같은 영급 조각은 하나로 합쳐 한 번만 표기
            u = unary_union([p.buffer(0) for kk, p in marks if kk == k])
            merged += [(k, p) for p in getattr(u, "geoms", [u])]
        for k, part in sorted(merged, key=lambda m: -m[1].area):
            if part.area < min_area:
                continue
            away = part.difference(ctx.pweb.boundary.buffer(min_gap * 0.6))   # 대상지 경계선 위는 피함
            if away.is_empty or away.area < min_area * 0.3:
                continue
            pt = away.representative_point()
            if any(pt.distance(q) < min_gap for q in placed):
                continue
            placed.append(pt)
            cv.ax.text(pt.x, pt.y, k, fontsize=11, fontweight="bold", color="#7f2704", ha="center", va="center",
                       zorder=12, bbox=dict(fc="white", ec="#7f2704", lw=0.8, alpha=0.85, pad=1.5))._fixed = True
    draw_parcel(cv, ctx.pweb)
    leg = [Patch(fc=colors[k], ec="#555", alpha=0.7, label=k) for k in colors if k in present]
    leg.append(Patch(fc="none", ec="#e60000", lw=2, label="대상지"))
    cv.decorate(legend=leg)


def map_forest_type(ctx, st, cv):
    _forest(ctx, cv, "FRTP_NM", FT_COL)


def map_forest_age(ctx, st, cv):
    _forest(ctx, cv, "AGCLS_NM", AG_COL, label_keys=("5영급",))


# ------------------------------------------------------------------ 산줄기
def _distance_arrow(cv, ctx, aw, bw, name, d, nearest):
    """대상지 경계 → 산줄기 최단 이격거리 화살표(양쪽 화살머리)와 거리 표기.
    산줄기가 도면 밖이면 도면 가장자리까지만 그리고(한쪽 화살머리) '도면 밖'으로 적는다."""
    from shapely.geometry import LineString
    same = [v["dist_m"] for v in nearest.values() if v and v.get("name") == name and v.get("dist_m")]
    d = same[0] if same else d                      # 검토문구와 같은 거리 값
    xmin, xmax, ymin, ymax = cv.extent
    mx_, my_ = (xmax - xmin) * 0.03, (ymax - ymin) * 0.03
    inner = box(xmin + mx_, ymin + my_, xmax - mx_, ymax - my_)
    seg = LineString([(aw.x, aw.y), (bw.x, bw.y)])
    inside = inner.contains(bw)
    vis = seg.intersection(inner)
    if vis.is_empty or vis.length == 0:
        return
    (x0, y0), (x1, y1) = (aw.x, aw.y), (bw.x, bw.y) if inside else list(vis.coords)[-1]
    cv.ax.annotate("", xy=(x1, y1), xytext=(x0, y0), zorder=30,
                   arrowprops=dict(arrowstyle="<|-|>" if inside else "-|>", color="#d50000", lw=2.2,
                                   mutation_scale=18, shrinkA=0, shrinkB=0))
    # 거리 글자는 화살표 옆(대상지 반대쪽)에 둔다
    vx, vy = x1 - x0, y1 - y0
    L = math.hypot(vx, vy) or 1
    nx, ny = -vy / L, vx / L
    cx, cy = ctx.center
    mid = ((x0 + x1) / 2, (y0 + y1) / 2)
    if (mid[0] - cx) * nx + (mid[1] - cy) * ny < 0:     # 대상지 중심에서 멀어지는 쪽 법선
        nx, ny = -nx, -ny
    txt = f"{name + ' ' if name else ''}{_dist_txt(d)}" + ("" if inside else " (도면 밖)")
    half_w = len(txt) * 6.0                          # 글자 상자 반폭(pt) 근사 — 세로 화살표에서 글자가 선을 덮지 않게
    off = (nx * (14 + half_w * abs(nx)), ny * (14 + 10 * abs(ny)))
    t = cv.ax.annotate(txt, mid, xytext=off, textcoords="offset points", fontsize=12,
                       fontweight="bold", color="#d50000", ha="center", va="center", zorder=31,
                       bbox=dict(fc="white", ec="#d50000", lw=0.8, alpha=0.9, pad=1.5))
    t._fixed = True


def map_ridge(ctx: Ctx, st: dict, cv: MapCanvas):
    from ..analysis import ridge as ridge_mod
    feats, cfg = ridge_mod.load(ctx.p5186, _radius(cv, ctx))
    colors = {"백두대간": "#c62828", "정맥": "#1565c0", "기맥": "#00695c", "지맥": "#7b1fa2"}
    r = ctx.analysis.get("ridge") or {}
    cr = r.get("crossing") or []
    seen_lab = {e["name"] for e in cr}     # 통과 산줄기는 콜아웃으로 표기
    present = set()
    for f in feats:
        g = to_web(f.geom)
        cls = ridge_mod.norm_cls(f.get(cfg["cls"]))
        cv.draw(g, color=colors.get(cls, "#7b1fa2"), linewidth=3.2, zorder=8)
        name = ridge_mod.clean(gisio.name_of(f, cfg["name"]))
        clip = g.intersection(_ebox(cv))
        if not clip.is_empty:
            present.add(cls)                 # 범례에는 도면에 보이는 산줄기만
        if name and name not in seen_lab and not clip.is_empty:
            mid = clip.interpolate(0.5, normalized=True)
            cv.ax.text(mid.x, mid.y, name, fontsize=12, color="#4a148c", fontweight="bold", zorder=9,
                       bbox=dict(fc="white", ec="none", alpha=0.75, pad=1))
            seen_lab.add(name)
    if cr:
        e = cr[0]
        target = next((to_web(f.geom) for f in feats if ridge_mod.clean(gisio.name_of(f, cfg["name"])) == e["name"]
                       and f.geom.distance(ctx.p5186) < 1), None)
        if target is not None:
            pt = target.intersection(ctx.pweb.buffer(200)).representative_point()
            cv.callout(f"{e['name']}\n(대상지 통과 약 {e['cross_m']:,}m)", (pt.x, pt.y),
                       (st["callout_dx"], st["callout_dy"]), color="#4a148c", away_from=ctx.center)
    else:                # 통과하지 않으면 가장 가까운 산줄기까지 최단 이격거리를 양쪽 화살표로
        near = min(feats, key=lambda f: f.geom.distance(ctx.p5186), default=None)
        if near is not None:
            from shapely.ops import nearest_points
            a5, b5 = nearest_points(ctx.p5186, near.geom)
            d = a5.distance(b5)
            if d > 0:
                _distance_arrow(cv, ctx, to_web(a5), to_web(b5), ridge_mod.clean(gisio.name_of(near, cfg["name"])),
                                d, r.get("nearest") or {})
    draw_parcel(cv, ctx.pweb)
    leg = [Line2D([0], [0], color=colors[c], lw=3, label=c) for c in colors if c in present]
    leg.append(Patch(fc="none", ec="#e60000", lw=2, label="대상지"))
    cv.decorate(legend=leg)


# ------------------------------------------------------------------ 경사도
def map_slope(ctx: Ctx, st: dict, cv: MapCanvas):
    from ..analysis import slope as sl
    pg = None
    if sl.precise_source(ctx.opts) is not None:
        b5186 = gisio.reproject(_ebox(cv), WEB, gisio.WORK_CRS).bounds
        try:
            pg = sl.precise_grid(b5186, ctx.opts)
        except Exception:
            pg = None
    if pg is not None:
        xs, ys, S, _src = pg
        xe = np.append(xs - sl.CELL / 2, xs[-1] + sl.CELL / 2)
        ye = np.append(ys + sl.CELL / 2, ys[-1] - sl.CELL / 2)
        XE, YE = np.meshgrid(xe, ye)
        X, Y = gisio.transformer(gisio.WORK_CRS, WEB).transform(XE, YE)
        S = np.ma.masked_invalid(S)
    else:
        tr = gisio.transformer(WEB, "EPSG:4326")
        lo0, la0 = tr.transform(cv.extent[0], cv.extent[2])
        lo1, la1 = tr.transform(cv.extent[1], cv.extent[3])
        lon_e, lat_e, S = sl.slope_grid((lo0, la0, lo1, la1))
        LON, LAT = np.meshgrid(lon_e, lat_e)
        X, Y = gisio.transformer("EPSG:4326", WEB).transform(LON, LAT)
    colors = ["#2e7d32", "#9ccc65", "#ffee58", "#ffa726", "#ef5350", "#8e0000"]
    cv.ax.pcolormesh(X, Y, S, cmap=ListedColormap(colors), norm=BoundaryNorm([0, 5, 10, 15, 20, 25, 90], 6),
                     alpha=0.6, zorder=5, shading="flat")
    draw_parcel(cv, ctx.pweb)
    names = ["5° 미만", "5~10°", "10~15°", "15~20°", "20~25°", "25° 이상"]
    leg = [Patch(fc=c, ec="none", alpha=0.7, label=n) for c, n in zip(colors, names)]
    leg.append(Patch(fc="none", ec="#e60000", lw=2, label="대상지"))
    cv.decorate(legend=leg)


# ------------------------------------------------------------------ 수질오염총량
def map_basin(ctx: Ctx, st: dict, cv: MapCanvas):
    from ..analysis import basin as basin_mod
    main = ((ctx.analysis.get("basin") or {}).get("main") or {}).get("name")
    eb = _ebox(cv)
    for h in basin_mod.load_basins(ctx.p5186, _radius(cv, ctx)):
        g = to_web(h["_f"].geom)
        if not g.intersects(eb):
            continue
        hit = h["name"] == main
        cv.draw(g, facecolor="#ffcc80" if hit else "#b3e5fc", edgecolor="#1a237e", linewidth=1.8,
                alpha=0.45, zorder=5)
        # 이름표: 보이는 유역의 가운데(경계선 위가 아니라 안쪽), 대상지와 겹치지 않게 — 인출 화살표 없음
        c = label_point(g.intersection(eb), ctx.pweb.buffer(max(ctx.size_m, 300) / cv.k))
        if h["name"] and c is not None:
            label = f"{h['name']}\n({ctx.analysis['basin']['main']['label']})" if hit else h["name"]
            cv.ax.text(c.x, c.y, label, fontsize=15, fontweight="bold", color="#0d1b5e", ha="center",
                       va="center", zorder=9, bbox=dict(fc="white", ec="none", alpha=0.7, pad=1))
    draw_parcel(cv, ctx.pweb)
    leg = [Patch(fc="#ffcc80", ec="#1a237e", alpha=0.6, label=f"{main or '해당'} 단위유역"),
           Patch(fc="#b3e5fc", ec="#1a237e", alpha=0.6, label="인접 단위유역"),
           Patch(fc="none", ec="#e60000", lw=2, label="대상지")]
    cv.decorate(legend=leg)


# ------------------------------------------------------------------ 수계
def map_water(ctx: Ctx, st: dict, cv: MapCanvas):
    from ..analysis import water as wt
    R = _radius(cv, ctx)
    eb = _ebox(cv)
    for f in gisio.load_layer(config.layer("river_surface"), ctx.p5186, R):
        cv.draw(to_web(f.geom), facecolor="#4fc3f7", edgecolor="#0277bd", linewidth=0.8, alpha=0.8, zorder=6)
    for f in gisio.load_layer(config.layer("small_river"), ctx.p5186, R):
        cv.draw(to_web(f.geom), facecolor="#80deea", edgecolor="#00838f", linewidth=0.4, alpha=0.5, zorder=5)
    has_lake = False
    if config.lake_files():                       # 수치지형도 저수지·호소(이름 있는 도형)
        for i, (d, f) in enumerate(wt.lake_features(ctx.p5186, R)[0]):
            g = to_web(f.geom)
            if not g.intersects(eb):
                continue
            has_lake = True
            cv.draw(g, facecolor="#7e57c2", edgecolor="#4527a0", linewidth=1.2, alpha=0.8, zorder=7)
            if i == 0 or f.geom.area >= 100000:   # 최근접과 큰 저수지만 이름 표기
                pt = g.intersection(eb).representative_point()
                label = str(f.get("NAME", "")).strip()
                if i == 0 and d > 0:
                    label += f"\n{lake_dist(d)}"
                xmin, xmax, ymin, ymax = cv.extent             # 이름표가 도면 밖으로 잘리지 않게
                mx, my = (xmax - xmin) * 0.07, (ymax - ymin) * 0.07
                tx = pt.x
                if i == 0:                                     # 최근접 이름표는 도형을 가리지 않게 옆에 둔다
                    left, right = g.intersection(eb).bounds[0], g.intersection(eb).bounds[2]
                    side = (xmax - xmin) * 0.085
                    tx = right + side if right + 2 * side < xmax else left - side
                cv.ax.text(min(max(tx, xmin + mx), xmax - mx), min(max(pt.y, ymin + my), ymax - my), label,
                           fontsize=11 if i == 0 else 10, color="#311b92", fontweight="bold", zorder=45,
                           ha="center", va="center", bbox=dict(fc="white", ec="#4527a0" if i == 0 else "none",
                                                               alpha=0.9, pad=2))
    labeled = set()
    try:
        rivers = wt.river_features(ctx.p5186, R)
    except Exception:
        rivers = []
    for f in rivers:
        g = to_web(f.geom)
        cv.draw(g, facecolor="#1565c0", edgecolor="#0d47a1", linewidth=1.2, alpha=0.75, zorder=8)
        nm = str(f.get("riv_nm", ""))
        clip = g.intersection(eb)
        if nm and nm not in labeled and not clip.is_empty:
            mid = clip.representative_point()
            cv.ax.text(mid.x, mid.y, f"{nm}\n({f.get('cat_nam', '')})", fontsize=10, color="#0d1b5e",
                       fontweight="bold", zorder=9, ha="center", bbox=dict(fc="white", ec="none", alpha=0.85, pad=1))
            labeled.add(nm)
    w = ctx.analysis.get("water") or {}
    tgt = w.get("local") or w.get("national")
    if tgt:
        g = next((to_web(f.geom) for f in rivers if f.get("riv_nm") == tgt["name"]), None)
        if g is not None:
            from shapely.ops import nearest_points
            pt = nearest_points(g, ctx.pweb)[0]
            cv.callout(f"{tgt['name']}({tgt['cat']})\n대상지 경계로부터 {_dist_txt(tgt['dist_m'])}", (pt.x, pt.y),
                       (st["callout_dx"], st["callout_dy"]), fs=11, away_from=ctx.center)
    draw_parcel(cv, ctx.pweb)
    leg = [Patch(fc="#1565c0", ec="#0d47a1", alpha=0.8, label="국가·지방하천"),
           Patch(fc="#80deea", ec="#00838f", alpha=0.6, label="소하천구역"),
           Patch(fc="#4fc3f7", ec="#0277bd", label="하천 수면"),
           *([Patch(fc="#7e57c2", ec="#4527a0", label="저수지·호소")] if has_lake else []),
           Patch(fc="none", ec="#e60000", lw=2, label="대상지")]
    cv.decorate(legend=leg)


# ------------------------------------------------------------------ 겨울철 조류 동시센서스 (육상태양광)
def map_census(ctx: Ctx, st: dict, cv: MapCanvas):
    prot = config.layer("protect")
    R = _radius(cv, ctx)
    eb = _ebox(cv)
    nearest = None
    for key, fc, ec, lab in (("census", "#ffb74d", "#e65100", "겨울철 조류 동시센서스 지역"),
                             ("migratory", "#ce93d8", "#6a1b9a", "철새도래지")):
        feats = gisio.load_layer(prot[key], ctx.p5186, R)
        for f in feats:
            g = to_web(f.geom)
            if not g.intersects(eb):
                continue
            cv.draw(g, facecolor=fc, edgecolor=ec, linewidth=1.2, alpha=0.6, zorder=6)
            nm = gisio.name_of(f, prot[key].get("name"))
            c = g.intersection(eb).representative_point()
            if nm:
                cv.ax.text(c.x, c.y, nm, fontsize=11, fontweight="bold", color=ec, ha="center", zorder=9,
                           bbox=dict(fc="white", ec="none", alpha=0.8, pad=1))
            if key == "census":
                d = f.geom.distance(ctx.p5186)
                if nearest is None or d < nearest[0]:
                    nearest = (d, nm, g)
    if nearest and nearest[0] > 0:
        from shapely.ops import nearest_points
        pt = nearest_points(nearest[2], ctx.pweb)[0]
        cv.callout(f"{nearest[1]} 동시센서스 지역\n대상지로부터 {_dist_txt(nearest[0])}", (pt.x, pt.y),
                   (st["callout_dx"], st["callout_dy"]), color="#e65100", fs=11, away_from=ctx.center)
    draw_parcel(cv, ctx.pweb)
    leg = [Patch(fc="#ffb74d", ec="#e65100", alpha=0.7, label="겨울철 조류 동시센서스 지역"),
           Patch(fc="#ce93d8", ec="#6a1b9a", alpha=0.7, label="철새도래지"),
           Patch(fc="none", ec="#e60000", lw=2, label="대상지")]
    cv.decorate(legend=leg)


# ------------------------------------------------------------------ 산사태위험지도 (자료 연동 전: 안내 그림)
LS_COLORS = {"1": "#ff0000", "2": "#ffc800", "3": "#b6ff8f", "4": "#33c3ff"}


def map_landslide(ctx: Ctx, st: dict, cv: MapCanvas):
    """생활안전지도 산사태위험지도(WMS, EPSG:4326)를 배경지도 위에 겹친다."""
    from ..analysis import landslide as ls
    tr = gisio.transformer(WEB, "EPSG:4326")
    lo0, la0 = tr.transform(cv.extent[0], cv.extent[2])
    lo1, la1 = tr.transform(cv.extent[1], cv.extent[3])
    w, h = ls.grid_size((lo0, la0, lo1, la1), 3.0)
    try:
        img = ls.fetch((lo0, la0, lo1, la1), w, h)
        # 경위도 격자 → 웹메르카토르: 좁은 범위라 위도 방향 선형 근사 오차는 무시할 수준
        cv.ax.imshow(np.asarray(img), extent=cv.extent, origin="upper", alpha=0.75, zorder=5,
                     interpolation="nearest")
        ok = True
    except Exception as e:
        x, y = cv.rel(0.5, 0.88)
        cv.ax.text(x, y, f"산사태위험지도 조회 실패 — 확인 필요\n{str(e)[:60]}", fontsize=13, fontweight="bold",
                   color="#b71c1c", ha="center", va="center", zorder=60,
                   bbox=dict(fc="white", ec="#b71c1c", alpha=0.95, pad=6))
        ok = False
    draw_parcel(cv, ctx.pweb)
    leg = ([Patch(fc=c, ec="none", alpha=0.85, label=f"{g}등급") for g, c in LS_COLORS.items()] if ok else [])
    leg.append(Patch(fc="none", ec="#e60000", lw=2, label="대상지"))
    cv.decorate(legend=leg, legend_title="산사태위험등급")


# ------------------------------------------------------------------ 용도지역
# 토지이음 용도지역 도면과 비슷한 색 (이름에 든 말 → 색). 위에서부터 처음 맞는 것.
ZONE_COL = [("전용주거", "#ffeb3b"), ("일반주거", "#fff176"), ("준주거", "#ffd54f"), ("주거", "#fff59d"),
            ("중심상업", "#ef5350"), ("일반상업", "#f48fb1"), ("근린상업", "#f8bbd0"), ("유통상업", "#f06292"),
            ("상업", "#f8a5c2"), ("전용공업", "#9575cd"), ("일반공업", "#b39ddb"), ("준공업", "#d1c4e9"),
            ("공업", "#c5b3e6"), ("보전녹지", "#2e7d32"), ("생산녹지", "#c5e17a"), ("자연녹지", "#8fe05a"),
            ("녹지", "#9ccc65"), ("계획관리", "#6fc3d1"), ("생산관리", "#a9d6ee"), ("보전관리", "#c7f0f0"),
            ("관리", "#b2ebf2"), ("농림", "#b3f2a5"), ("자연환경보전", "#37a148")]


def _zone_color(name: str) -> str:
    return next((c for k, c in ZONE_COL if k in name), "#e0e0e0")


def map_zoning(ctx: Ctx, st: dict, cv: MapCanvas):
    """용도지역도(V-World 도시·관리·농림·자연환경보전) + 대상지 경계. 조회가 실패하면 예외."""
    from shapely.geometry import shape
    from .. import vworld
    xmin, xmax, ymin, ymax = cv.extent
    view = box(xmin, ymin, xmax, ymax)
    x0, y0, x1, y1 = gisio.reproject(view, "EPSG:3857", "EPSG:4326").bounds
    eb = _ebox(cv)
    W, H = xmax - xmin, ymax - ymin
    parcel_zone = unary_union([ctx.pweb.buffer(max(ctx.size_m, 300) / cv.k * 0.15),
                               box(xmax - W * 0.15, ymax - H * 0.17, xmax, ymax)])      # 방위표 자리
    present: dict[str, str] = {}
    labels = []
    for layer in ("LT_C_UQ111", "LT_C_UQ112", "LT_C_UQ113", "LT_C_UQ114"):
        for f in vworld.get_features(layer, f"BOX({x0},{y0},{x1},{y1})", size=1000):
            name = (f.get("properties") or {}).get("uname")
            if not name:
                continue
            g = gisio.reproject(shape(f["geometry"]), "EPSG:4326", "EPSG:3857")
            if not g.is_valid:
                g = g.buffer(0)
            if not g.intersects(eb):
                continue
            col = _zone_color(name)
            present[name] = col
            cv.draw(g, facecolor=col, edgecolor="#6b7a6b", linewidth=0.8, alpha=1.0, zorder=5)
            labels.append((name, g.intersection(eb)))
    draw_parcel(cv, ctx.pweb)
    area_min = (xmax - xmin) * (ymax - ymin) * 0.012
    for name, g in sorted(labels, key=lambda t: -t[1].area):
        if g.area < area_min:
            continue
        pt = label_point(g, parcel_zone)
        if pt is None:
            continue
        x = min(max(pt.x, xmin + W * 0.06), xmax - W * 0.06)          # 가장자리에서 글자가 잘리지 않게
        t = cv.ax.text(x, pt.y, name, fontsize=12, fontweight="bold", color="#1b3b1b", ha="center", va="center",
                       zorder=30, path_effects=HALO)
        t._fixed = True
    order = [k for k, _ in ZONE_COL]
    names = sorted(present, key=lambda n: next((i for i, k in enumerate(order) if k in n), 99))
    h = [Patch(fc=present[n], ec="#6b7a6b", label=n) for n in names]
    h.append(Patch(fc="none", ec="#e60000", lw=2, label="대상지"))
    cv.decorate(legend=h, legend_title="용도지역",
                legend_kw=dict(fontsize=12, title_fontsize=13, framealpha=1.0, edgecolor="black", fancybox=False))


FUNCS = dict(zoning=map_zoning, loc=map_loc, eco=map_eco, forest_type=map_forest_type, forest_age=map_forest_age,
             ridge=map_ridge, slope=map_slope, basin=map_basin, water=map_water,
             census=map_census, landslide=map_landslide)


WATER_MAX_WIDTH = 11000


def water_width(ctx: Ctx, width_m: float) -> float:
    """최근접 저수지·호소 전체가 수계도 안에 들어오는 폭 (현재 폭 이상, 최대 WATER_MAX_WIDTH)."""
    from ..analysis import water as wt
    if not config.lake_files():
        return width_m
    named = wt.lake_features(ctx.p5186, config.radius("lake"))[0]
    if not named:
        return width_m
    c, (x0, y0, x1, y1) = ctx.p5186.envelope.centroid, named[0][1].geom.bounds
    half_w = max(abs(x0 - c.x), abs(x1 - c.x), max(abs(y0 - c.y), abs(y1 - c.y)) * SPEC["water"]["aspect"])
    return max(width_m, min(round(half_w * 2 * 1.12, -2), WATER_MAX_WIDTH))


def ridge_width(ctx: Ctx, width_m: float) -> float:
    """가장 가까운 산줄기가 도면 안에 보이도록(통과하면 그대로), 최대 9km."""
    near = [v["dist_m"] for v in ((ctx.analysis.get("ridge") or {}).get("nearest") or {}).values() if v]
    if not near or (ctx.analysis.get("ridge") or {}).get("crossing"):
        return width_m
    return max(width_m, min(round(min(near) * 2 * 1.25, -2), 9000))


def fit_width(ctx: Ctx, width_m: float, aspect: float) -> float:
    """납작한 도면에서도 대상지 위아래가 잘리지 않는 폭 (현재 폭 이상)."""
    b, cy = ctx.p5186.bounds, ctx.p5186.centroid.y            # 도면 중심 = 대상지 무게중심
    return max(width_m, round(max(b[3] - cy, cy - b[1]) * 2 * 1.15 * aspect, -2))


def render(ctx: Ctx, key: str, settings: dict | None = None, aspect: float | None = None) -> str:
    """aspect: 검토서의 그림 칸 비율이 기본(SPEC)과 다를 때 그 비율로 그린다."""
    default = default_settings(ctx)[key]
    st = dict(default)
    st.update((settings or {}).get(key) or {})
    if any(st["width_m"] == max(w, round(ctx.size_m * m, -2)) for w, m in OLD_DEFAULTS.get(key, [])):
        st["width_m"] = default["width_m"]
    if key == "water" and st["width_m"] == default["width_m"]:       # 폭을 직접 바꾸지 않은 경우만 자동 확대
        st["width_m"] = water_width(ctx, st["width_m"])
    if key == "ridge" and st["width_m"] == default["width_m"]:
        st["width_m"] = ridge_width(ctx, st["width_m"])
    if aspect:
        st["width_m"] = fit_width(ctx, st["width_m"], aspect)
    cv = _canvas(ctx, key, st, aspect)
    FUNCS[key](ctx, st, cv)
    ctx.out_dir.mkdir(parents=True, exist_ok=True)
    path = ctx.out_dir / f"{key}.jpg"
    cv.save(path)
    return str(path)


def render_all(ctx: Ctx, settings=None, keys=None, progress=None) -> dict:
    out, errors = {}, {}
    keys = keys or MAPS
    for n, k in enumerate(keys):
        if progress:
            progress(n / len(keys), f"{MAP_TITLES[k]} 작성 중…")
        try:
            out[k] = render(ctx, k, settings)
        except Exception as e:
            errors[k] = config.mask(f"{type(e).__name__}: {e}")
    if progress:
        progress(1.0, "지도 작성 완료")
    return {"paths": out, "errors": errors}
