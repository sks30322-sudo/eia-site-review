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
