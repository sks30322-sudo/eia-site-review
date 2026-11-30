"""산사태위험지도 (생활안전지도 WMS, 산림청 자료) — 대상지 내 위험등급(1~4) 비율.

WMS 이미지(EPSG:4326)의 픽셀 색을 config.yaml 의 색-등급 대응으로 분류하고,
대상지 폴리곤 안 픽셀만 집계한다. 칠해지지 않은 픽셀은 5등급(없음)·비산지로 본다.
"""
from __future__ import annotations

import io
import math
import urllib.parse
import urllib.request

import numpy as np
import shapely
from PIL import Image

from .. import config

MAX_PX = 2000


def _cfg():
    return config.layer("landslide")


def fetch(bbox4326, width: int, height: int) -> Image.Image:
    """WMS GetMap (투명 PNG)."""
    key = config.api_key("landslide")
    q = dict(srs="EPSG:4326", bbox=",".join(f"{v:.6f}" for v in bbox4326), format="image/png",
             width=str(width), height=str(height), transparent="TRUE")
    url = f"{_cfg()['url']}?serviceKey={urllib.parse.quote(key)}&" + urllib.parse.urlencode(q)
    last = None
    for _ in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "eia-site-review"}),
                                        timeout=90) as r:
                data = r.read()
            if data[:4] != b"\x89PNG":
                raise RuntimeError("산사태위험지도 API 오류: " + config.mask(data[:200].decode("utf-8", "replace")))
            return Image.open(io.BytesIO(data)).convert("RGBA")
        except urllib.error.HTTPError as e:
            raise RuntimeError("산사태위험지도 API 오류: " + config.mask(e.read()[:200].decode("utf-8", "replace")))
        except RuntimeError:
            raise
        except Exception as e:
            last = e
    raise RuntimeError(config.mask(f"산사태위험지도 API 연결 실패: {last}"))


def classify(img: Image.Image) -> np.ndarray:
    """픽셀별 등급 배열 (0 = 미표시)."""
    a = np.asarray(img)
    g = np.zeros(a.shape[:2], dtype=np.uint8)
    for grade, cols in _cfg()["colors"].items():
        for c in cols:
            m = (a[..., 3] > 0) & (a[..., 0] == c[0]) & (a[..., 1] == c[1]) & (a[..., 2] == c[2])
            g[m] = int(grade)
    return g


def grid_size(bounds4326, cell_m: float):
    lo0, la0, lo1, la1 = bounds4326
    lat = math.radians((la0 + la1) / 2)
    w_m = (lo1 - lo0) * 111320 * math.cos(lat)
    h_m = (la1 - la0) * 110540
    w, h = max(int(w_m / cell_m), 64), max(int(h_m / cell_m), 64)
    s = min(1.0, MAX_PX / max(w, h))
    return max(int(w * s), 32), max(int(h * s), 32)


def analyze(p5186, p4326=None) -> dict:
    from .. import gisio
    if p4326 is None:
        p4326 = gisio.reproject(p5186, gisio.WORK_CRS, "EPSG:4326")
    b = p4326.buffer(0.0005).bounds
    w, h = grid_size(b, float(_cfg().get("cell_m", 5)))
    grades = classify(fetch(b, w, h))
    lon = b[0] + (np.arange(w) + 0.5) * (b[2] - b[0]) / w
    lat = b[3] - (np.arange(h) + 0.5) * (b[3] - b[1]) / h
    LON, LAT = np.meshgrid(lon, lat)
    inside = shapely.contains_xy(p4326, LON, LAT)
    n = int(inside.sum())
    if n == 0:
        return {"error": "대상지 내 분석 셀 없음"}
    pct = {str(k): round(float(((grades == k) & inside).sum()) / n * 100, 1) for k in (1, 2, 3, 4)}
    return {
        "grade_pct": pct,
        "g12_pct": round(pct["1"] + pct["2"], 1),
        "none_pct": round(100 - sum(pct.values()), 1),        # 5등급(없음)·비산지
        "source": "생활안전지도 산사태위험지도(산림청)",
        "cell_m": round(((b[2] - b[0]) * 111320 * math.cos(math.radians(p4326.centroid.y))) / w, 1),
    }
