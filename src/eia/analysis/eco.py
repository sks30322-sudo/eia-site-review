"""생태자연도 등급 비율.

1순위: 국립생태원 생태자연도 WFS API (공공데이터포털, EcologyzmpService/wfs/getEcologyzmpWFS, EPSG:5186)
       1·2등급과 별도관리지역(9)을 조회하고 나머지는 '3등급(등급 미부여지 포함)'으로 계산한다.
2순위: NAS/보조 폴더의 시도별 생태자연도 shp (API 실패 시).
eczmGr 코드: 1·2·3등급, 9=별도관리지역(국립공원·보호구역 등 타 법률 보전지역, 평가 속성 없음).
  계룡산·태안해안 국립공원 내부가 9로 들어 있는 것으로 확인(2026-12).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import pickle
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from lxml import etree
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.ops import unary_union

from .. import config, gisio

WFS_OP = "wfs/getEcologyzmpWFS"
TYPE = "tbl_opn_eczm"
MAXF = 500
NS = {"gml": "http://www.opengis.net/gml", "open": "kr.nie-ecobank"}


# ====================================================================== API
def _api():
    endpoint, key = config.api_endpoint_key("eco")
    return endpoint.rstrip("/"), key


def _coords(el):
    txt = el.findtext("gml:coordinates", namespaces=NS) or ""
    return [tuple(map(float, p.split(",")[:2])) for p in txt.split()]


def _parse(xml: bytes):
    root = etree.fromstring(xml)
    out = []
    for fm in root.iter("{%s}featureMember" % NS["gml"]):
        ft = fm[0]
        fid = ft.get("fid")
        grade = (ft.findtext("open:eczm_grad", namespaces=NS) or "").strip()
        polys = []
        for pg in ft.iter("{%s}Polygon" % NS["gml"]):
            outer = pg.find("gml:outerBoundaryIs/gml:LinearRing", NS)
            if outer is None:
                continue
            holes = [_coords(r) for r in pg.findall("gml:innerBoundaryIs/gml:LinearRing", NS)]
            p = Polygon(_coords(outer), [h for h in holes if len(h) >= 4])
            if not p.is_valid:
                p = p.buffer(0)
            if not p.is_empty:
                polys.append(p)
        if polys:
            g = polys[0] if len(polys) == 1 else unary_union(polys)
            out.append((fid, grade, g))
    return out


TIMEOUT = 45                 # 초. 정상 응답은 수 초 이내
DOWN_HOLD = 30 * 60          # 서버 장애(5xx·시간 초과) 판정 후 이 시간 동안은 바로 shp로 대체
_down: tuple[float, str] | None = None   # (판정 시각, 사유)


class ApiDown(RuntimeError):
    """원본 서버 무응답(504 등) — 재시도하지 않고 shp로 넘어간다."""


def _check_down():
    if _down and time.monotonic() - _down[0] < DOWN_HOLD:
        raise ApiDown(f"생태자연도 API 서버 응답 없음 (최근 판정, shp 사용): {_down[1]}")


def _mark_down(reason: str):
    global _down
    _down = (time.monotonic(), reason)
    raise ApiDown(config.mask(f"생태자연도 API 서버 응답 없음: {reason}"))


def _request(bbox, grade):
    _check_down()
    ep, key = _api()
    q = dict(typeName=TYPE, bbox=",".join(f"{v:.1f}" for v in bbox), maxFeatures=str(MAXF), eczmGr=grade)
    url = f"{ep}/{WFS_OP}?serviceKey={urllib.parse.quote(key)}&" + urllib.parse.urlencode(q)
    last = None
    for _ in range(2):
        try:
            with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
                data = r.read()
            if b"FeatureCollection" not in data[:600]:
                msg = re.sub(rb"\s+", b" ", data[:300]).decode("utf-8", "replace")
                raise RuntimeError(f"생태자연도 API 오류: {config.mask(msg)}")
            return _parse(data)
        except RuntimeError:
            raise
        except urllib.error.HTTPError as e:
            if e.code >= 500:                         # 502·503·504: 서버 장애 → 재시도 무의미
                _mark_down(f"HTTP {e.code} {e.reason}")
            raise RuntimeError(config.mask(f"생태자연도 API 오류: HTTP {e.code} {e.reason}"))
        except (TimeoutError, socket.timeout) as e:
            _mark_down(f"응답 시간 초과({TIMEOUT}초)")
        except urllib.error.URLError as e:
            if isinstance(e.reason, (TimeoutError, socket.timeout)):
                _mark_down(f"응답 시간 초과({TIMEOUT}초)")
            last = e
        except Exception as e:
            last = e
    raise RuntimeError(config.mask(f"생태자연도 API 연결 실패: {last}"))


def _fetch(bbox, grade, depth=0, acc=None):
    """bbox(5186)의 해당 등급 폴리곤. 500건 상한에 걸리면 4분할 재조회."""
    acc = {} if acc is None else acc
    feats = _request(bbox, grade)
    if len(feats) >= MAXF and depth < 6:
        x0, y0, x1, y1 = bbox
        xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
        for b in ((x0, y0, xm, ym), (xm, y0, x1, ym), (x0, ym, xm, y1), (xm, ym, x1, y1)):
            _fetch(b, grade, depth + 1, acc)
    else:
        for fid, g, geom in feats:
            acc[fid] = geom
    return acc


def api_grades(bbox5186, grades=("1", "2", "9")) -> dict[str, list]:
    """{'1':[geom..], '2':[..], '9':[..]} — 일 단위 캐시.
    별도관리지역(9)은 API가 이 코드를 지원하지 않을 수 있어 일반 오류면 빈 목록으로 둔다."""
    key = hashlib.md5(f"{bbox5186}{grades}{dt.date.today()}".encode()).hexdigest()[:16]
    cache = config.cache_dir("eco") / f"{key}.pkl"
    if cache.exists():
        return pickle.loads(cache.read_bytes())
    out = {}
    for g in grades:
        try:
            out[g] = list(_fetch(tuple(bbox5186), g).values())
        except ApiDown:
            raise
        except RuntimeError:
            if g != "9":
                raise
            out[g] = []
    cache.write_bytes(pickle.dumps(out))
    return out


# ====================================================================== shp (대체)
def eco_files(p5186) -> list[str]:
    files = config.gis_glob(config.layer("eco_glob"))
    return [f for f in files if gisio.layer_intersects(f, p5186.buffer(3000))]


def notice_name(path: str) -> str:
    m = re.search(r"\((.+?고시\s*제?\s*[\d-]+호)\)", os.path.dirname(path))
    return m.group(1) if m else os.path.basename(os.path.dirname(path))


def _shp_grades(p5186, radius):
    fld = config.layer("eco_field")
    grp = {"1": [], "2": [], "3": [], "9": []}
    files = eco_files(p5186)
    if not files:
        raise FileNotFoundError("생태자연도 shp 자료 없음")
    for f in files:
        for ft in gisio.load_near(f, p5186, radius, "cp949"):
            k = str(ft.get(fld, "")).strip()
            if k in grp:
                grp[k].append(ft.geom)
    return grp, sorted({notice_name(f) for f in files})


# ====================================================================== 공용
def load_grades(p5186, radius: float):
    """지도용 등급별 피처 {'1':[..],'2':[..],'3':[..]}."""
    try:
        g = api_grades(p5186.buffer(radius).bounds)
        return {"1": g["1"], "2": g["2"], "3": [], "9": g.get("9", [])}
    except Exception:
        grp, _ = _shp_grades(p5186, radius)
        return grp


def analyze(p5186, p4326=None) -> dict:
    total = p5186.area

    def share(geoms):
        parts = [g.intersection(p5186) for g in geoms if g.intersects(p5186)]
        return unary_union(parts).area / total * 100 if parts else 0.0

    try:
        g = api_grades(box(*p5186.bounds).buffer(10).bounds)
        g1, g2, g9 = share(g["1"]), share(g["2"]), share(g.get("9", []))
        return {
            "grade1_pct": round(g1, 1), "grade2_pct": round(g2, 1),
            "grade3_pct": None, "grade9_pct": round(g9, 1), "uncovered_pct": None,
            "grade3_incl_pct": round(max(100 - g1 - g2 - g9, 0), 1),
            "special_pct": round(g9, 1),
            "sources": [f"국립생태원 생태자연도 API (조회 {dt.date.today():%Y-%m-%d})"],
        }
    except Exception as e:
        api_err = str(e)
    grp, sources = _shp_grades(p5186, 0)
    areas = {k: share(v) for k, v in grp.items()}
    covered = sum(areas.values())
    return {
        "grade1_pct": round(areas["1"], 1), "grade2_pct": round(areas["2"], 1),
        "grade3_pct": round(areas["3"], 1), "grade9_pct": round(areas["9"], 1),
        "uncovered_pct": round(max(100 - covered, 0), 1),
        "grade3_incl_pct": round(areas["3"] + max(100 - covered, 0), 1),
        "special_pct": round(areas["9"], 1),
        "sources": sources,
        "warning": f"API 실패로 shp 사용: {api_err[:150]}",
    }
