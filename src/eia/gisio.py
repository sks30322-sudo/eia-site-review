"""shapefile 고속 근방 읽기 (기존 an.py / an3.py의 shx bbox 스캔 일반화).

모든 결과 geometry는 EPSG:5186(m)로 반환한다.
"""
from __future__ import annotations

import mmap
import os
import struct
import warnings
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import shapefile
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import box, shape
from shapely.ops import transform

from . import config

warnings.filterwarnings("ignore", module="shapefile")

WORK_CRS = "EPSG:5186"


@dataclass
class Feature:
    geom: object                 # shapely geometry (EPSG:5186)
    attrs: dict = field(default_factory=dict)
    idx: int = -1

    def get(self, k, default=None):
        return self.attrs.get(k, default)


@lru_cache(maxsize=None)
def transformer(src, dst) -> Transformer:
    return Transformer.from_crs(src, dst, always_xy=True)


def reproject(geom, src, dst=WORK_CRS):
    if str(src) == str(dst):
        return geom
    t = transformer(src, dst)
    return transform(lambda x, y, z=None: t.transform(x, y), geom)


@lru_cache(maxsize=None)
def layer_crs(path: str, override: str | None = None):
    if override:
        return CRS.from_user_input(override)
    prj = Path(path).with_suffix(".prj")
    if not prj.exists():
        return CRS.from_user_input(WORK_CRS)
    return CRS.from_wkt(prj.read_text(encoding="utf-8", errors="ignore"))


def _crs_key(crs) -> str:
    return crs.to_wkt()


@lru_cache(maxsize=None)
def shp_bounds(path: str):
    """shp 헤더의 전체 범위 (레이어 CRS)."""
    with open(path, "rb") as f:
        h = f.read(100)
    return struct.unpack("<4d", h[36:68])


def scan_bbox(path: str, bbox) -> list[int]:
    """shx 오프셋으로 레코드 bbox만 읽어 교차 후보 인덱스 반환."""
    minx, miny, maxx, maxy = bbox
    base = path[:-4]
    with open(base + ".shx", "rb") as f:
        shx = f.read()
    n = (len(shx) - 100) // 8
    hits = []
    with open(base + ".shp", "rb") as f:
        mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            for i in range(n):
                off = struct.unpack(">i", shx[100 + 8 * i:104 + 8 * i])[0] * 2
                t = struct.unpack("<i", mm[off + 8:off + 12])[0]
                if t == 0:
                    continue
                if t in (1, 11, 21):
                    x, y = struct.unpack("<2d", mm[off + 12:off + 28])
                    a = c = x
                    b = d = y
                else:
                    a, b, c, d = struct.unpack("<4d", mm[off + 12:off + 44])
                if c >= minx and a <= maxx and d >= miny and b <= maxy:
                    hits.append(i)
        finally:
            mm.close()
    return hits


def _reader(path: str, enc: str | None):
    return shapefile.Reader(path[:-4], encoding=enc or "cp949", encodingErrors="replace")


def bbox_in_layer(geom5186, radius: float, crs) -> tuple:
    """5186 대상지+반경 bbox를 레이어 CRS bbox로 변환(가장자리 밀도화)."""
    b = box(*geom5186.buffer(radius).bounds)
    b = shapely.segmentize(b, max(radius, 500) / 10)
    return reproject(b, WORK_CRS, crs).bounds


def load_near(path, geom5186, radius: float, enc: str | None = None, crs: str | None = None) -> list[Feature]:
    """대상지(5186) 반경 radius(m) bbox 안 레코드를 5186 geometry로 반환."""
    path = str(path)
    lcrs = layer_crs(path, crs)
    bb = bbox_in_layer(geom5186, radius, lcrs)
    idx = scan_bbox(path, bb)
    if not idx:
        return []
    r = _reader(path, enc)
    out = []
    for i in idx:
        try:
            g = shape(r.shape(i).__geo_interface__)
        except Exception:
            continue
        g = shapely.force_2d(g)
        if not g.is_valid:
            g = shapely.make_valid(g)
        g = reproject(g, lcrs, WORK_CRS)
        try:
            a = r.record(i).as_dict()
        except Exception:
            a = {}
        out.append(Feature(g, a, i))
    return out


def load_layer(cfg: dict, geom5186, radius: float) -> list[Feature]:
    return load_near(config.gis_path(cfg["path"]), geom5186, radius, cfg.get("enc"), cfg.get("crs"))


def guess_name_field(attrs: dict) -> str | None:
    for k, v in attrs.items():
        if isinstance(v, str) and v.strip() and not v.strip().replace(".", "").isdigit():
            return k
    return None


def name_of(f: Feature, field_name: str | None) -> str:
    if not field_name or field_name == "auto":
        field_name = guess_name_field(f.attrs)
    v = f.attrs.get(field_name, "") if field_name else ""
    return str(v).strip()


def nearest(features: list[Feature], geom5186):
    """(거리 m, Feature) 오름차순."""
    return sorted(((f.geom.distance(geom5186), f) for f in features), key=lambda x: x[0])


def layer_intersects(path: str, geom5186, crs: str | None = None) -> bool:
    lcrs = layer_crs(path, crs)
    bb = reproject(box(*geom5186.bounds), WORK_CRS, lcrs).bounds
    a, b, c, d = shp_bounds(path)
    return c >= bb[0] and a <= bb[2] and d >= bb[1] and b <= bb[3]


def exists(rel: str) -> bool:
    return os.path.exists(config.gis_path(rel))
