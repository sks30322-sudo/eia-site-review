"""경사도 (Horn 방법).

DEM 우선순위
  1) 정밀 DEM GeoTIFF (opts['dem_tif'])              → 10m×10m 격자 (골프장 규정 기준)
  2) 수치지형도 등고선 shp (opts['contour_shp'], 없으면 NAS 의 N3L_F0010000) → 선형 보간 10m×10m 격자
  3) SRTM 1″(약 30m) 자동 다운로드                    → 참고값 (위 자료가 없거나 대상지를 덮지 못할 때)
"""
from __future__ import annotations

import gzip
import math
import urllib.request

import numpy as np
import shapely

from .. import config, gisio

N = 3600          # SRTM 1 arcsec
BINS = [0, 5, 10, 15, 20, 25, 30, 90]
CELL = 10.0       # 정밀 격자(m)
ELEV_FIELDS = ("CONT", "CONT_", "HEIGHT", "ELEV", "ELEVATION", "Z", "등고수치", "높이", "표고", "수치")


# ====================================================================== SRTM
def _tile_name(lat: int, lon: int) -> str:
    return f"{'N' if lat >= 0 else 'S'}{abs(lat):02d}{'E' if lon >= 0 else 'W'}{abs(lon):03d}"


def _tile(lat: int, lon: int):
    name = _tile_name(lat, lon)
    f = config.cache_dir("dem") / f"{name}.hgt"
    if not f.exists():
        url = config.load()["dem"]["srtm_url"].format(ns=name[:3], tile=name)
        with urllib.request.urlopen(url, timeout=120) as r:
            f.write_bytes(gzip.decompress(r.read()))
    a = np.fromfile(f, dtype=">i2").reshape(N + 1, N + 1).astype(float)
    a[a < -1000] = np.nan
    return a


def srtm(lo0, la0, lo1, la1, pad=2):
    """경위도 범위 DEM 모자이크. 반환 (z, rows, cols) — 전역 인덱스 r=(90-lat)*N, c=(lon+180)*N."""
    r0 = int(math.floor((90 - la1) * N)) - pad
    r1 = int(math.ceil((90 - la0) * N)) + pad
    c0 = int(math.floor((lo0 + 180) * N)) - pad
    c1 = int(math.ceil((lo1 + 180) * N)) + pad
    z = np.full((r1 - r0 + 1, c1 - c0 + 1), np.nan)
    rows = np.arange(r0, r1 + 1)
    cols = np.arange(c0, c1 + 1)
    tl = 89 - rows // N
    tn = cols // N - 180
    for lat in np.unique(tl):
        for lon in np.unique(tn):
            a = _tile(int(lat), int(lon))
            ri = np.where(tl == lat)[0]
            ci = np.where(tn == lon)[0]
            z[np.ix_(ri, ci)] = a[np.ix_(rows[ri] % N, cols[ci] % N)]
    return z, rows, cols


def horn(z, dx, dy):
    dzdx = ((z[:-2, 2:] + 2 * z[1:-1, 2:] + z[2:, 2:]) - (z[:-2, :-2] + 2 * z[1:-1, :-2] + z[2:, :-2])) / (8 * dx)
    dzdy = ((z[2:, :-2] + 2 * z[2:, 1:-1] + z[2:, 2:]) - (z[:-2, :-2] + 2 * z[:-2, 1:-1] + z[:-2, 2:])) / (8 * dy)
    return np.degrees(np.arctan(np.hypot(dzdx, dzdy)))


def slope_grid(bounds4326):
    """SRTM: (lon_edges, lat_edges, S[deg])."""
    lo0, la0, lo1, la1 = bounds4326
    z, rows, cols = srtm(lo0, la0, lo1, la1)
    lat_c = 90 - rows / N
    dy = 6371008.8 * math.radians(1 / N)
    dx = dy * math.cos(math.radians(float(np.mean(lat_c))))
    S = horn(z, dx, dy)
    rr, cc = rows[1:-1], cols[1:-1]
    lat_e = 90 - (np.append(rr, rr[-1] + 1) - 0.5) / N
    lon_e = (np.append(cc, cc[-1] + 1) - 0.5) / N - 180
    return lon_e, lat_e, S


# ====================================================================== 정밀 DEM (EPSG:5186 10m 격자)
def _grid_axes(bounds5186, cell=CELL, pad=2):
    x0, y0, x1, y1 = bounds5186
    x0 = math.floor(x0 / cell) * cell - pad * cell
    y0 = math.floor(y0 / cell) * cell - pad * cell
    x1 = math.ceil(x1 / cell) * cell + pad * cell
    y1 = math.ceil(y1 / cell) * cell + pad * cell
    xs = np.arange(x0 + cell / 2, x1, cell)                 # 셀 중심
    ys = np.arange(y1 - cell / 2, y0, -cell)                # 북→남
    return xs, ys


def z_from_tif(path, bounds5186, cell=CELL):
    import rasterio
    from rasterio.warp import Resampling, reproject
    xs, ys = _grid_axes(bounds5186, cell)
    dst = np.full((len(ys), len(xs)), np.nan, dtype="float64")
    from rasterio.transform import from_origin
    tr = from_origin(xs[0] - cell / 2, ys[0] + cell / 2, cell, cell)
    with rasterio.open(path) as src:
        reproject(rasterio.band(src, 1), dst, dst_transform=tr, dst_crs=gisio.WORK_CRS,
                  dst_nodata=np.nan, resampling=Resampling.bilinear,
                  src_nodata=src.nodata)
    return xs, ys, dst


def _elev_field(attrs: dict, prefer: str | None):
    if prefer and prefer in attrs:
        return prefer
    for k in attrs:
        if k.upper() in ELEV_FIELDS or k in ELEV_FIELDS:
            return k
    for k, v in attrs.items():         # 숫자 필드 중 첫 번째
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return k
    return None


def z_from_contours(path, bounds5186, field=None, cell=CELL, step=5.0):
    """path: 등고선 shp 한 개 또는 목록(도엽·시도별 여러 파일)."""
    from scipy.interpolate import griddata
    box = shapely.box(*bounds5186)
    paths = [path] if isinstance(path, (str, bytes)) or hasattr(path, "__fspath__") else list(path)
    feats = []
    for p in paths:
        feats += gisio.load_near(p, box, 300, None)
    if not feats:
        raise ValueError("등고선 자료가 대상지 범위를 포함하지 않음")
    fld = _elev_field(feats[0].attrs, field)
    if fld is None:
        raise ValueError("등고선 표고 필드를 찾을 수 없음")
    pts, vals = [], []
    for f in feats:
        try:
            h = float(f.attrs.get(fld))
        except (TypeError, ValueError):
            continue
        lines = [f.geom] if f.geom.geom_type == "LineString" else list(getattr(f.geom, "geoms", []))
        for ln in lines:
            if ln.length == 0:
                continue
            n = max(int(ln.length / step), 1)
            for d in np.linspace(0, ln.length, n + 1):
                p = ln.interpolate(d)
                pts.append((p.x, p.y))
                vals.append(h)
    xs, ys = _grid_axes(bounds5186, cell)
    X, Y = np.meshgrid(xs, ys)
    z = griddata(np.array(pts), np.array(vals), (X, Y), method="linear")
    return xs, ys, z


def precise_source(opts) -> tuple[str, object] | None:
    """쓸 수 있는 정밀 지형 자료: ('tif'|'contour', 경로 또는 목록). 직접 지정한 것이 우선, 다음은 NAS 수치지형도."""
    opts = opts or {}
    if opts.get("dem_tif"):
        return "tif", opts["dem_tif"]
    if opts.get("contour_shp"):
        return "contour", opts["contour_shp"]
    auto = config.contour_files()
    return ("contour", auto) if auto else None


def precise_grid(bounds5186, opts):
    """정밀 DEM 경사 격자 (xs, ys, S, 출처) — 쓸 자료가 없으면 None. 대상지를 덮지 못하면 예외."""
    opts = opts or {}
    srcinfo = precise_source(opts)
    if srcinfo is None:
        return None
    if srcinfo[0] == "tif":
        xs, ys, z = z_from_tif(srcinfo[1], bounds5186)
        src = "정밀 DEM(GeoTIFF)"
    else:
        xs, ys, z = z_from_contours(srcinfo[1], bounds5186, opts.get("contour_field"))
        src = "수치지형도 등고선 보간"
    S = np.full_like(z, np.nan)
    S[1:-1, 1:-1] = horn(z, CELL, CELL)
    return xs, ys, S, src


# ====================================================================== 분석
def _stats(s: np.ndarray, base: dict) -> dict:
    st = dict(base, cells=int(s.size), mean=round(float(np.mean(s)), 1), max=round(float(np.max(s)), 1))
    for lo in (15, 20, 25, 30):
        st[f"ge{lo}"] = round(float(np.mean(s >= lo) * 100), 1)
    st["bins"] = {f"{BINS[i]}~{BINS[i + 1]}": round(float(np.mean((s >= BINS[i]) & (s < BINS[i + 1])) * 100), 1)
                  for i in range(len(BINS) - 1)}
    return st


def analyze(p5186, p4326=None, opts=None) -> dict:
    if p4326 is None:
        p4326 = gisio.reproject(p5186, gisio.WORK_CRS, "EPSG:4326")
    fallback = None
    try:
        pg = precise_grid(p5186.bounds, opts)
    except Exception as e:                       # 자료가 대상지를 덮지 못하거나 읽기 실패 → SRTM
        pg, fallback = None, f"수치지형도 DEM 불가({str(e)[:60]}) → SRTM"
    if pg is not None:
        xs, ys, S, src = pg
        X, Y = np.meshgrid(xs, ys)
        m = shapely.contains_xy(p5186, X, Y) & ~np.isnan(S)
        s = S[m]
        if s.size:
            cov = m.sum() / max(shapely.contains_xy(p5186, X, Y).sum(), 1) * 100
            return _stats(s, {"dem": f"{src} 10m×10m", "reference_only": False,
                              "coverage_pct": round(float(cov), 1)})
    lon_e, lat_e, S = slope_grid(p4326.buffer(0.002).bounds)
    LC, LA = np.meshgrid((lon_e[:-1] + lon_e[1:]) / 2, (lat_e[:-1] + lat_e[1:]) / 2)
    m = shapely.contains_xy(p4326, LC, LA) & ~np.isnan(S)
    s = S[m]
    if s.size == 0:
        return {"error": "대상지 내 DEM 셀 없음(면적이 너무 작음)"}
    base = {"dem": "SRTM 1″(약 30m)", "reference_only": True}
    if fallback:
        base["dem_note"] = fallback
    return _stats(s, base)
