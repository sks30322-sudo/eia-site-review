"""하류 유하거리: 수치지형도 하천중심선(N3L_E0020000)을 하류 방향으로 이어 가며 길이를 누적한다.

자료의 선 방향은 흐름 방향과 무관하고 곳곳이 끊겨 있어 다음 순서로 추적한다.
  1) 대상지 경계의 최저점에서 가장 가까운 물길에 붙인다 (시작 구간은 직선, 유하거리에 포함하고 따로 표시)
  2) 이어진 선 묶음 안에서 가장 낮은 곳(같으면 가장 먼 곳)까지 따라간다
  3) 거기서 끊기면 가까운(30 → 100 → 300m) 더 높지 않은 다음 물길로 잇고 2)를 반복한다
흐름 방향은 지형 고도(SRTM 30m)로 정하므로 평지에서는 틀릴 수 있다. 결과는 지도에서 경로를 확인해야 한다.
"""
from __future__ import annotations

import collections
import heapq
import math
import re

import numpy as np
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree

from .. import config, gisio, vworld

STATUS_OK = "산정"
STATUS_NO_DATA = "자료 미확보"
TAG = "하천중심선 자동 산정, 경로 확인 필요"
JOIN_STEPS = (30.0, 100.0, 300.0)     # 끊긴 물길을 잇는 최대 거리(m)
CLIMB_MAX = 12.0                      # 지나온 최저점보다 이만큼 넘게 높은 곳으로는 가지 않는다 (DEM 오차 허용치)
RISE_TOL = 3.0                        # 끊긴 곳을 이을 때 다음 지점이 현재보다 이만큼 높아도 허용
INTAKE_ON_PATH_M = 300.0              # 취수장이 경로에서 이 거리 안이면 하류 경로상에 있는 것으로 본다
ZONE_TOUCH_M = 20.0                   # 중심선이 보호구역 경계에서 이 거리 안이면 닿은 것으로 본다
SNAP_MAX_M = 500.0                    # 취수장 위치 → 물길 최대 거리
LOWLAND_M = 25.0                      # 이 표고 이하의 저지대는 고도 오차가 실제 높낮이보다 커서
LOWLAND_TOL = 8.0                     # 이 차이까지는 같은 높이로 보고 더 멀리 이어지는 쪽을 따른다


def _q(p) -> tuple:
    return (round(float(p[0])), round(float(p[1])))


class Network:
    """하천중심선 그래프. 노드 = 선 끝점과 T자 접합점, elev_fn([(x, y)…]) → 표고 배열."""

    def __init__(self, lines, elev_fn):
        self.elev_fn = elev_fn
        ends = {_q(c[k]) for c, _ in lines for k in (0, -1)}
        self.edges = []                       # [u, v, coords, name, length] 또는 None(분할됨)
        self.adj = collections.defaultdict(set)
        self.elev: dict = {}
        for coords, name in lines:
            c = [(float(p[0]), float(p[1])) for p in coords]
            cut = [0] + [i for i in range(1, len(c) - 1) if _q(c[i]) in ends] + [len(c) - 1]
            for i, j in zip(cut, cut[1:]):
                if j > i:
                    self._add(_q(c[i]), _q(c[j]), c[i:j + 1], name)
        self._set_elev(list(self.adj))
        self.base = [k for k, e in enumerate(self.edges) if e]
        self.geoms = [LineString(self.edges[k][2]) for k in self.base]
        self.tree = STRtree(self.geoms) if self.geoms else None
        self.children: dict = {}              # 분할된 선 → 새 선 두 개

    def _add(self, u, v, coords, name) -> int:
        k = len(self.edges)
        length = float(sum(math.dist(a, b) for a, b in zip(coords, coords[1:])))
        self.edges.append([u, v, coords, name, length])
        self.adj[u].add(k)
        self.adj[v].add(k)
        return k

    def _set_elev(self, nodes):
        if nodes:
            for n, z in zip(nodes, self.elev_fn(nodes)):
                self.elev[n] = float(z) if np.isfinite(z) else 1e9

    def _leaves(self, k):
        if k in self.children:
            for c in self.children[k]:
                yield from self._leaves(c)
        else:
            yield k

    def near_edges(self, xy, radius):
        """(거리, 선 번호) 가까운 순. 분할된 선은 현재 조각으로."""
        if not self.tree:
            return []
        p = Point(xy)
        out = []
        for i in self.tree.query(p.buffer(radius * 1.01 + 1)):
            for k in self._leaves(self.base[i]):
                d = LineString(self.edges[k][2]).distance(p)
                if d <= radius:
                    out.append((d, k))
        return sorted(out)

    def split(self, k, xy):
        """선 k에서 xy에 가장 가까운 점에 노드를 만들고 그 노드를 반환."""
        u, v, coords, name, _ = self.edges[k]
        line = LineString(coords)
        s = line.project(Point(xy))
        pt = line.interpolate(s)
        node = _q((pt.x, pt.y))
        if node in (u, v) or s <= 1 or s >= line.length - 1:
            return u if s <= line.length / 2 else v
        acc, i = 0.0, 0
        while i < len(coords) - 2 and acc + math.dist(coords[i], coords[i + 1]) < s:
            acc += math.dist(coords[i], coords[i + 1])
            i += 1
        a = coords[:i + 1] + [(pt.x, pt.y)]
        b = [(pt.x, pt.y)] + coords[i + 1:]
        self.adj[u].discard(k)
        self.adj[v].discard(k)
        self.children[k] = (self._add(u, node, a, name), self._add(node, v, b, name))
        self.edges[k] = None
        if node not in self.elev:
            self._set_elev([node])
        return node

    def snap(self, xy, max_m):
        """xy에서 가장 가까운 물길 위 노드 → (노드, 거리). 없으면 None."""
        for r in (50, 200, max_m):
            near = self.near_edges(xy, min(r, max_m))
            if near:
                d, k = near[0]
                return self.split(k, xy), d
        return None

    def _dijkstra(self, src, floor):
        """src 에서 내려가는 방향(지나온 최저점 + CLIMB_MAX 이하)으로만 갈 수 있는 최단 거리."""
        dist, prev, heap = {src: 0.0}, {}, [(0.0, src)]
        low = {src: min(floor, self.elev[src])}
        done = set()
        while heap:
            d, u = heapq.heappop(heap)
            if u in done:
                continue
            done.add(u)
            for k in self.adj[u]:
                a, b, _, _, length = self.edges[k]
                v = b if a == u else a
                if v in done or self.elev[v] > low[u] + CLIMB_MAX:
                    continue
                if d + length < dist.get(v, math.inf):
                    dist[v] = d + length
                    prev[v] = (u, k)
                    low[v] = min(low[u], self.elev[v])
                    heapq.heappush(heap, (d + length, v))
        return dist, prev

    def _join(self, out, used, ceiling):
        """끊긴 끝 out 에서 가까운(30 → 100 → 300m) 새 물길 지점. 표고가 ceiling 이하여야 한다."""
        for r in JOIN_STEPS:
            for _, k in self.near_edges(out, r):
                u, v = self.edges[k][:2]
                if u in used and v in used:
                    continue
                line = LineString(self.edges[k][2])
                pt = line.interpolate(line.project(Point(out)))
                if float(self.elev_fn([(pt.x, pt.y)])[0]) > ceiling:
                    continue
                node = self.split(k, out)
                if node not in used:
                    return node
        return None

    def trace(self, start, max_m) -> dict:
        """start 노드에서 하류로 max_m 까지. coords(연속 경로), length_m, names, joins, rise_m, end."""
        coords, names, joins, used = [start], [], [], set()
        state = {"total": 0.0, "end": "no_link", "low": self.elev[start], "rise": 0.0}

        def add_name(name, step):
            if not name:
                return
            if names and names[-1]["name"] == name:
                names[-1]["to_m"] = state["total"]
            else:
                names.append({"name": name, "from_m": state["total"] - step, "to_m": state["total"]})

        def push(points, name, node) -> bool:
            for p in points:
                step = math.dist(coords[-1], p)
                if step == 0:
                    continue
                if state["total"] + step >= max_m:
                    f = (max_m - state["total"]) / step
                    q = coords[-1]
                    coords.append((q[0] + (p[0] - q[0]) * f, q[1] + (p[1] - q[1]) * f))
                    state.update(total=max_m, end="limit")
                    add_name(name, step * f)
                    return False
                coords.append(p)
                state["total"] += step
                add_name(name, step)
            state["low"] = min(state["low"], self.elev[node])
            state["rise"] = max(state["rise"], self.elev[node] - state["low"])
            return True

        cur = start
        for _ in range(500):
            dist, prev = self._dijkstra(cur, state["low"])
            fresh = [n for n in dist if n not in used]
            used.update(dist)
            if not fresh:
                break
            zmin = min(self.elev[n] for n in fresh)
            tol = LOWLAND_TOL if zmin <= LOWLAND_M else 1.0
            out = max((n for n in fresh if self.elev[n] <= zmin + tol), key=lambda n: dist[n])
            path, u = [], out
            while u != cur:
                pu, k = prev[u]
                path.append((k, pu, u))
                u = pu
            for k, a, b in reversed(path):
                c = self.edges[k][2]
                if not push(c if self.edges[k][0] == a else c[::-1], self.edges[k][3], b):
                    break
            if state["end"] == "limit":
                break
            node = self._join(out, used, min(self.elev[out] + RISE_TOL, state["low"] + CLIMB_MAX))
            if node is None:
                break
            joins.append(math.dist(coords[-1], node))
            cur = node
            if not push([node], "", node):
                break
        return {"coords": coords, "length_m": state["total"], "names": names, "joins": joins,
                "rise_m": state["rise"], "end": state["end"]}


def low_point(parcel, elev_fn) -> tuple:
    """대상지 경계의 최저점 (배수 방향 추정)."""
    pts = []
    for p in getattr(parcel, "geoms", [parcel]):
        ring = p.exterior
        n = max(40, min(400, int(ring.length / 5)))
        pts += [ring.interpolate(i / n, normalized=True) for i in range(n)]
    xy = [(p.x, p.y) for p in pts]
    z = np.array(elev_fn(xy), dtype=float)
    z[~np.isfinite(z)] = np.inf
    return xy[int(np.argmin(z))]


def parse_point(text: str):
    """'위도, 경도'(순서 무관) 또는 주소 → (lon, lat). 실패 시 ValueError."""
    s = (text or "").strip()
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(?:,|\s)\s*(-?\d+(?:\.\d+)?)", s)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        lat, lon = (a, b) if a < b else (b, a)
        if not (32 <= lat <= 40 and 123 <= lon <= 133):
            raise ValueError("좌표가 국내 범위가 아닙니다. '위도, 경도'(예: 36.5, 127.0)로 입력하세요")
        return lon, lat
    pt = vworld.geocode(s)
    if pt is None:
        raise ValueError(f"주소를 찾을 수 없습니다: {s}")
    return pt


def _to_work(lon, lat) -> tuple:
    p = gisio.reproject(Point(lon, lat), "EPSG:4326", gisio.WORK_CRS)
    return (p.x, p.y)


def zone_distances(line: LineString, zones, approach: float, parcel) -> list[dict]:
    """zones: [(이름, geometry)] → 대상지가 속하거나 하류 경로가 닿는 구역의 유하거리(시작 구간 포함), 가까운 순."""
    best: dict = {}
    for name, g in zones:
        if g.intersects(parcel):
            d = 0.0
        else:
            hit = line.intersection(g.buffer(ZONE_TOUCH_M))
            if hit.is_empty:
                continue
            d = approach + min(line.project(Point(c)) for part in getattr(hit, "geoms", [hit]) for c in part.coords)
        key = name or "(명칭 없음)"
        best[key] = min(d, best.get(key, math.inf))
    return [{"name": k, "flow_m": round(v)} for k, v in sorted(best.items(), key=lambda kv: kv[1])]


def intake_relation(net: Network, main: dict, intake_xy, parcel, approach: float, max_m: float,
                    reach_m: float = 15000.0) -> dict:
    """취수장과의 관계. relation: down(대상지 하류에 취수장) / up(대상지가 취수장 하류) / none / unknown."""
    p = Point(intake_xy)
    out = {"straight_m": round(parcel.distance(p)), "relation": "unknown", "flow_m": None, "off_path_m": None}
    line = LineString(main["coords"]) if len(main["coords"]) > 1 else None
    if line is not None and line.distance(p) <= INTAKE_ON_PATH_M:
        out.update(relation="down", flow_m=round(approach + line.project(p)), off_path_m=round(line.distance(p)))
        return out
    snapped = net.snap(intake_xy, SNAP_MAX_M)
    if snapped:
        node, off = snapped
        sub = net.trace(node, max_m)
        if len(sub["coords"]) > 1:
            sl = LineString(sub["coords"])
            start = Point(main["coords"][0])
            if sl.distance(start) <= 50 or sl.distance(parcel) <= 100:
                target = start if sl.distance(start) <= 50 else parcel.centroid
                out.update(relation="up", flow_m=round(sl.project(target)), off_path_m=round(off))
                return out
    # 하류 경로가 기준거리 이상 이어졌는데 만나지 않았으면 '없음', 중간에 끊겼거나 취수장이 물길과 멀면 판단 불가
    if snapped and approach + main["length_m"] >= reach_m:
        out["relation"] = "none"
    return out


# ------------------------------------------------------------------ 자료 읽기
class SrtmElev:
    """대상 범위의 SRTM 30m 를 한 번 읽어 두고 점 표고(주변 3×3 최솟값 = 물길 바닥에 가깝게)를 조회."""

    def __init__(self, bounds):
        from pyproj import Transformer

        from . import slope
        self.tf = Transformer.from_crs(gisio.WORK_CRS, "EPSG:4326", always_xy=True)
        x0, y0, x1, y1 = bounds
        lon, lat = self.tf.transform([x0, x0, x1, x1], [y0, y1, y0, y1])
        self.n = slope.N
        self.z, self.rows, self.cols = slope.srtm(min(lon), min(lat), max(lon), max(lat), pad=4)

    def __call__(self, xys):
        a = np.asarray(xys, dtype=float)
        lon, lat = self.tf.transform(a[:, 0], a[:, 1])
        r = np.round((90 - np.asarray(lat)) * self.n).astype(int) - self.rows[0]
        c = np.round((np.asarray(lon) + 180) * self.n).astype(int) - self.cols[0]
        h, w = self.z.shape
        stack = [self.z[np.clip(r + i, 0, h - 1), np.clip(c + j, 0, w - 1)] for i in (-1, 0, 1) for j in (-1, 0, 1)]
        return np.maximum(np.fmin.reduce(stack), 0.0)       # 해수면 아래 값은 자료 오차로 보고 0 처리


def load_lines(p5186, radius):
    cfg = config.layer("stream_line")
    out = []
    for path in config.stream_files():
        for f in gisio.load_near(path, p5186, radius, cfg.get("enc")):
            name = str(f.get(cfg.get("name", "NAME")) or "").strip()
            for g in getattr(f.geom, "geoms", [f.geom]):
                if g.geom_type == "LineString" and len(g.coords) > 1:
                    out.append((list(g.coords), name))
    return out


def load_zones(p5186, radius):
    """상수원보호구역 (V-World API + NAS shp). API 가 실패하면 일부만으로 판정하지 않도록 오류 처리."""
    from . import protect
    cfg = config.layer("protect")["water_source"]
    feats, _, warn = protect.load(cfg, p5186, radius)
    if warn:
        raise RuntimeError(warn)
    return [(f.attrs.get("_name") or "상수원보호구역", f.geom) for f in feats]


def profile(coords, elev_fn, step: float = 100.0) -> dict:
    """경로를 step 간격으로 잘라 표고를 읽고, 튀는 값(교량 등)을 중앙값으로 거른 뒤
    오르막 최대 높이와 저지대가 시작되는 거리를 구한다."""
    line = LineString(coords)
    ds = np.arange(0.0, line.length + step, step).clip(max=line.length)
    z = np.asarray(elev_fn([line.interpolate(d).coords[0] for d in ds]), dtype=float)
    pad = np.pad(z, 3, mode="edge")
    sm = np.array([np.median(pad[i:i + 7]) for i in range(len(z))])
    rise = float(np.max(sm - np.minimum.accumulate(sm)))
    low = np.nonzero(sm <= LOWLAND_M)[0]
    return {"rise_m": rise, "lowland_from_m": float(ds[low[0]]) if len(low) else None}


def review_reasons(approach: float, main: dict) -> list[str]:
    join_total, join_max = sum(main["joins"]), max(main["joins"], default=0)
    review = []
    if main["rise_m"] > 8:
        review.append(f"경로에 {main['rise_m']:.0f}m 오르막 구간이 있어 흐름 방향 확인 필요")
    low = main.get("lowland_from_m")
    if low is not None and main["length_m"] - low >= 2000:
        review.append(f"하류 {(approach + low) / 1000:.1f}km 부터 저지대(표고 {LOWLAND_M:.0f}m 이하)라 "
                      "고도만으로 흐름 방향을 정하기 어려움 — 지도에서 경로 확인")
    if join_max > 100 or join_total > 500:
        review.append(f"끊긴 물길을 이은 구간 합 {join_total:,.0f}m(최대 {join_max:,.0f}m)")
    if approach > 300:
        review.append(f"대상지에서 물길까지 {approach:,.0f}m 떨어져 있어 배수 방향 확인 필요")
    if main["end"] != "limit":
        review.append(f"하류 {(approach + main['length_m']) / 1000:.1f}km 에서 이어갈 물길이 없음(그 아래는 산정 불가)")
    return review


def analyze(p5186, p4326=None, opts: dict | None = None) -> dict:
    opts = opts or {}
    if not config.stream_files():
        return {"status": STATUS_NO_DATA}
    cfg = config.layer("stream_line")
    radius, max_m = float(cfg.get("radius", 22000)), float(cfg.get("max_m", 21000))
    lines = load_lines(p5186, radius)
    if not lines:
        return {"status": "반경 내 하천중심선 없음(자료 범위 확인 필요)"}
    elev = SrtmElev(p5186.buffer(radius + 3000).bounds)
    net = Network(lines, elev)

    manual_start = (opts.get("flow_start") or "").strip()
    origin = _to_work(*parse_point(manual_start)) if manual_start else low_point(p5186, elev)
    snapped = net.snap(origin, 1000)
    if not snapped:
        return {"status": "시작점 1km 안에 하천중심선 없음(배수 시작점 직접 지정 필요)"}
    start, approach = snapped
    main = net.trace(start, max_m)
    line = LineString(main["coords"]) if len(main["coords"]) > 1 else LineString([start, start])
    if len(main["coords"]) > 1:
        main.update(profile(main["coords"], elev))

    res = {"status": STATUS_OK, "approach_m": round(approach), "river_m": round(main["length_m"]),
           "length_m": round(approach + main["length_m"]), "end": main["end"], "manual_start": bool(manual_start),
           "names": [{"name": n["name"], "from_m": round(approach + n["from_m"]), "to_m": round(approach + n["to_m"])}
                     for n in main["names"] if n["to_m"] - n["from_m"] >= 100],
           "joins": {"count": len(main["joins"]), "total_m": round(sum(main["joins"])),
                     "max_m": round(max(main["joins"], default=0))},
           "rise_m": round(main["rise_m"], 1), "review": review_reasons(approach, main),
           "zones": [], "zones_error": None, "intake": None, "intake_auto": None}
    wgs = gisio.reproject(line.simplify(5), gisio.WORK_CRS, "EPSG:4326")
    org = gisio.reproject(Point(origin), gisio.WORK_CRS, "EPSG:4326")
    res["path"] = [[round(c[0], 6), round(c[1], 6)] for c in wgs.coords]
    res["origin"] = [round(org.x, 6), round(org.y, 6)]
    try:
        res["zones"] = zone_distances(line, load_zones(p5186, radius), approach, p5186)
    except Exception as e:
        res["zones_error"] = "상수원보호구역 조회 실패: " + config.mask(str(e))[:120]

    where = (opts.get("intake_location") or "").strip()
    if where:
        try:
            lon, lat = parse_point(where)
            pt = _to_work(lon, lat)
            straight = p5186.distance(Point(pt))
            if straight > radius:
                info = {"straight_m": round(straight), "relation": "far", "flow_m": None}
            else:
                info = intake_relation(net, main, pt, p5186, approach, max_m)
            res["intake"] = dict(info, location=where, lonlat=[round(lon, 6), round(lat, 6)])
        except Exception as e:
            res["intake"] = {"relation": "error", "location": where, "error": config.mask(str(e))[:150]}
    else:
        res["intake_auto"] = auto_intake(net, main, p5186, approach, max_m)
    return res


def auto_intake(net: Network, main: dict, p5186, approach: float, max_m: float) -> dict:
    """재난안전데이터의 취·정수장 후보와 하류 경로의 관계. 실패해도 유하거리 결과는 유지한다."""
    from . import intake
    try:
        found = intake.nearby(p5186)
        for item in found["items"]:
            rel = intake_relation(net, main, item.pop("xy"), p5186, approach, max_m)
            item.update(relation=rel["relation"], flow_m=rel["flow_m"])
        return found
    except Exception as e:
        return {"error": config.mask(str(e))[:150]}
