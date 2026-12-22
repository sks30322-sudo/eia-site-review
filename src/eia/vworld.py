"""V-World API (지오코딩·필지·데이터·WMTS 타일). 키는 오류 메시지에서 가린다."""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request

from . import config

BASE = "https://api.vworld.kr/req"


class VWorldError(RuntimeError):
    pass


def _get(url: str, timeout=30, tries=4) -> bytes:
    last = None
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # 네트워크 일시 오류 재시도
            last = e
            time.sleep(0.6 * (k + 1))
    raise VWorldError(config.mask(f"{type(last).__name__}: {last}"))


def _json(endpoint: str, params: dict) -> dict:
    params = dict(params, key=config.api_key("vworld"))
    raw = _get(f"{BASE}/{endpoint}?" + urllib.parse.urlencode(params))
    d = json.loads(raw)["response"]
    if d.get("status") not in ("OK", "NOT_FOUND"):
        raise VWorldError(config.mask(str(d.get("error") or d.get("status"))))
    return d


def geocode(address: str, kind: str = "PARCEL") -> tuple[float, float] | None:
    d = _json("address", dict(service="address", request="getcoord", version="2.0", crs="EPSG:4326",
                              type=kind, format="json", address=address))
    if d.get("status") != "OK":
        if kind == "PARCEL":
            return geocode(address, "ROAD")
        return None
    p = d["result"]["point"]
    return float(p["x"]), float(p["y"])


MAX_FILTER_LEN = 1500          # 주소창(GET)에 실을 도형 글자 수 상한. 넘으면 414(Request-URI Too Long)


def geom_filter(geom4326) -> str:
    """대상지 도형을 geomFilter 문자열로. 꼭짓점이 많아 길어지면 단순화를 점점 세게 하고, 그래도 길면 사각 범위(BOX).
    단순화한 도형은 '후보를 모으는 용도'이므로 호출한 쪽에서 실제 도형과 겹침을 다시 확인해야 한다."""
    import shapely
    for tol in (0.00001, 0.00003, 0.0001, 0.0003, 0.001):
        g = geom4326.simplify(tol)
        if g.is_empty or not g.is_valid:
            continue
        wkt = shapely.to_wkt(g, rounding_precision=6).replace(" ((", "((")
        if len(wkt) <= MAX_FILTER_LEN:
            return wkt
    x0, y0, x1, y1 = geom4326.bounds
    return f"BOX({x0:.6f},{y0:.6f},{x1:.6f},{y1:.6f})"


def get_features(data: str, geom_filter: str, size: int = 1000, attr_filter: str | None = None) -> list[dict]:
    """데이터 API GetFeature (EPSG:4326 GeoJSON features). 페이지 자동 순회."""
    out, page = [], 1
    while True:
        p = dict(service="data", request="GetFeature", data=data, format="json", geometry="true",
                 crs="EPSG:4326", domain="localhost", size=str(size), page=str(page), geomFilter=geom_filter)
        if attr_filter:
            p["attrFilter"] = attr_filter
        d = _json("data", p)
        if d.get("status") != "OK":
            break
        feats = d["result"]["featureCollection"]["features"]
        out += feats
        total = int(d.get("page", {}).get("total", 1))
        if page >= total:
            break
        page += 1
    return out


def tile_url(layer: str, z: int, ty: int, tx: int) -> str:
    ext = "png" if layer in ("Base", "Hybrid") else "jpeg"
    return f"{BASE}/wmts/1.0.0/{config.api_key('vworld')}/{layer}/{z}/{ty}/{tx}.{ext}"


def fetch_tile(layer: str, z: int, ty: int, tx: int) -> bytes:
    return _get(tile_url(layer, z, ty, tx), timeout=20)
