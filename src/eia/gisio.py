"""shapefile 고속 근방 읽기 (기존 an.py / an3.py의 shx bbox 스캔 일반화).

모든 결과 geometry는 EPSG:5186(m)로 반환한다.
"""
from __future__ import annotations

import hashlib
import mmap
import os
import struct
import warnings
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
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


INDEX_MIN_BYTES = 100_000_000     # 이보다 큰 선·면 shp 는 레코드 범위 색인을 PC에 저장해 두고 쓴다 (NAS 임의 읽기가 느림)


def build_record_bounds(path: str, block: int = 32 * 1024 * 1024):
    """모든 레코드의 bbox (n×4, 선·면 shp 전용). 빈 도형은 NaN. 파일을 앞에서부터 한 번만 읽는다."""
    base = path[:-4]
    with open(base + ".shx", "rb") as f:
        offs = np.frombuffer(f.read()[100:], dtype=">i4")[0::2].astype(np.int64) * 2
    out = np.full((len(offs), 4), np.nan)
    order = np.argsort(offs, kind="stable")
    so = offs[order]
    with open(base + ".shp", "rb") as f:
        i = 0
        while i < len(so):
            start = int(so[i])
            f.seek(start)
            data = np.frombuffer(f.read(block), dtype=np.uint8)
            # 레코드 머리 44바이트(번호·길이·종류·bbox)가 블록 안에 온전히 있는 것까지 처리
            j = int(np.searchsorted(so, start + len(data) - 44, side="right"))
            if j <= i:          # 파일 끝의 짧은(빈) 레코드
                break
            p = so[i:j] - start
            types = data[p[:, None] + np.arange(8, 12)].view("<i4")[:, 0]
            vals = data[p[:, None] + np.arange(12, 44)].view("<f8").copy()
            vals[types == 0] = np.nan
            out[order[i:j]] = vals
            i = j
    return out


@lru_cache(maxsize=4)
def record_bounds(path: str):
    st = os.stat(path)
    key = hashlib.sha1(f"{path}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8")).hexdigest()[:20]
    cache = config.cache_dir("shpidx") / f"{key}.npy"
    if cache.exists():
        try:
            return np.load(cache)
        except (OSError, ValueError):
            pass
    out = build_record_bounds(path)
    try:
        tmp = cache.with_suffix(".tmp.npy")
        np.save(tmp, out)
        os.replace(tmp, cache)
    except OSError:
        pass
    return out


@lru_cache(maxsize=None)
def _shape_type(path: str) -> int:
    with open(path, "rb") as f:
        return struct.unpack("<i", f.read(36)[32:36])[0]


def scan_bbox(path: str, bbox) -> list[int]:
    """shx 오프셋으로 레코드 bbox만 읽어 교차 후보 인덱스 반환."""
    minx, miny, maxx, maxy = bbox
    base = path[:-4]
    if os.path.getsize(base + ".shp") >= INDEX_MIN_BYTES and _shape_type(path) not in (1, 11, 21, 8, 18, 28):
        bb = record_bounds(path)
        hit = (bb[:, 2] >= minx) & (bb[:, 0] <= maxx) & (bb[:, 3] >= miny) & (bb[:, 1] <= maxy)
        return np.flatnonzero(hit).tolist()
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
