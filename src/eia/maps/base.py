"""기존 mapslib.py 이식: 배경 타일(캐시·재시도), 도면 장식(방위·축척·범례)."""
from __future__ import annotations

import io
import math
from concurrent.futures import ThreadPoolExecutor

import matplotlib

matplotlib.use("Agg")
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager as fm
from matplotlib.patches import PathPatch
from matplotlib.patches import Polygon as MPoly
from matplotlib.path import Path as MPath
from matplotlib.patches import Rectangle
from PIL import Image

from .. import config, gisio, vworld

R0 = 156543.03392804097
ORIGIN = 20037508.342789244
WEB = "EPSG:3857"

_font = config.load().get("font", "Malgun Gothic")
if _font not in {f.name for f in fm.fontManager.ttflist}:
    for f in fm.findSystemFonts():
        if "malgun" in f.lower():
            fm.fontManager.addfont(f)
plt.rcParams["font.family"] = _font
plt.rcParams["axes.unicode_minus"] = False

HALO = [pe.withStroke(linewidth=4, foreground="white")]
DARK = [pe.withStroke(linewidth=4, foreground="#222222")]


def to_web(g5186):
    return gisio.reproject(g5186, gisio.WORK_CRS, WEB)


def _tile_xy(x, y, z):
    res = R0 / 2 ** z
    return int((x + ORIGIN) / (res * 256)), int((ORIGIN - y) / (res * 256))


def _tile(layer, z, ty, tx):
    f = config.cache_dir(f"tiles/{layer}/{z}") / f"{ty}_{tx}.img"
    if f.exists() and f.stat().st_size > 0:
        return Image.open(io.BytesIO(f.read_bytes())).convert("RGB")
    try:
        data = vworld.fetch_tile(layer, z, ty, tx)
        im = Image.open(io.BytesIO(data)).convert("RGB")
        f.write_bytes(data)
        return im
    except Exception:
        return None


def basemap(xmin, ymin, xmax, ymax, layer="Base", minpx=1300):
    z = 10
    while z < 18 and (xmax - xmin) / (R0 / 2 ** z) < minpx:
        z += 1
    x0, y1 = _tile_xy(xmin, ymin, z)
    x1, y0 = _tile_xy(xmax, ymax, z)
    W, H = (x1 - x0 + 1) * 256, (y1 - y0 + 1) * 256
    img = Image.new("RGB", (W, H), (235, 235, 235))
    jobs = [(tx, ty) for tx in range(x0, x1 + 1) for ty in range(y0, y1 + 1)]
    with ThreadPoolExecutor(8) as ex:
        tiles = list(ex.map(lambda j: _tile(layer, z, j[1], j[0]), jobs))
    missing = 0
    for (tx, ty), im in zip(jobs, tiles):
        if im is None:
            missing += 1
            continue
        img.paste(im, ((tx - x0) * 256, (ty - y0) * 256))
    res = R0 / 2 ** z
    gx0 = x0 * 256 * res - ORIGIN
    gy1 = ORIGIN - y0 * 256 * res
    return img, (gx0, gx0 + W * res, gy1 - H * res, gy1), missing


class MapCanvas:
    """extent(3857), 종횡비, 배경 투명도로 도면 생성."""

    def __init__(self, center_web, width_m, aspect, layer="Base", alpha=0.6, lat=36.5, dpi=170):
        self.k = math.cos(math.radians(lat))          # 3857 단위→실거리 보정
        w = width_m / self.k
        h = w / aspect
        cx, cy = center_web
        self.extent = (cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2)
        self.fig = plt.figure(figsize=(10, 10 / aspect), dpi=dpi)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        ax = self.ax
        xmin, xmax, ymin, ymax = self.extent
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
        ax.set_aspect("equal")
        ax.axis("off")
        img, ext, self.missing = basemap(xmin, ymin, xmax, ymax, layer)
        ax.imshow(img, extent=ext, origin="upper", alpha=alpha, zorder=0, interpolation="bilinear")
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)

    # 상대좌표(0~1) → 지도좌표
    def rel(self, fx, fy):
        xmin, xmax, ymin, ymax = self.extent
        return xmin + (xmax - xmin) * fx, ymin + (ymax - ymin) * fy

    def contains(self, x, y):
        xmin, xmax, ymin, ymax = self.extent
        return xmin < x < xmax and ymin < y < ymax

    def draw(self, g, **kw):
        draw_geom(self.ax, g, **kw)

    def decorate(self, scale_m=None, legend=None, legend_title="범 례", legend_kw=None):
        ax = self.ax
        xmin, xmax, ymin, ymax = self.extent
        W, H = xmax - xmin, ymax - ymin
        nx, ny = xmax - W * 0.05, ymax - H * 0.04
        ax.annotate("", xy=(nx, ny), xytext=(nx, ny - H * 0.07),
                    arrowprops=dict(arrowstyle="-|>", color="black", lw=2), zorder=40)
        ax.text(nx, ny + H * 0.005, "N", ha="center", va="bottom", fontsize=13, fontweight="bold", zorder=40)
        if scale_m is None:
            target = W * self.k * 0.2
            scale_m = min([100, 200, 250, 500, 1000, 2000, 2500, 5000], key=lambda s: abs(s - target))
        L = scale_m / self.k
        x0, y0 = xmin + W * 0.03, ymin + H * 0.035
        ax.add_patch(Rectangle((x0, y0), L / 2, H * 0.008, fc="black", ec="black", zorder=40))
        ax.add_patch(Rectangle((x0 + L / 2, y0), L / 2, H * 0.008, fc="white", ec="black", zorder=40))
        lab = f"{scale_m / 1000:g} km" if scale_m >= 1000 else f"{scale_m} m"
        ax.text(x0 + L / 2, y0 + H * 0.014, lab, ha="center", va="bottom", fontsize=11, zorder=40,
                bbox=dict(fc="white", ec="none", alpha=0.7, pad=1))
        if legend:
            kw = dict(loc="lower right", fontsize=11, framealpha=0.95, title=legend_title, title_fontsize=12)
            kw.update(legend_kw or {})
            leg = ax.legend(handles=legend, **kw)
            leg.set_zorder(50)
            return leg

    def callout(self, text, xy, dxy_rel=None, color="#0d1b5e", fs=13, away_from=None):
        """dxy_rel=(dx,dy) 지도 폭/높이 비율. None이면 away_from(대상지 중심) 반대 방향으로 자동 배치."""
        xmin, xmax, ymin, ymax = self.extent
        if dxy_rel is None or None in dxy_rel:
            vx, vy = (xy[0] - away_from[0], xy[1] - away_from[1]) if away_from else (-1, 1)
            n = math.hypot(vx / (xmax - xmin), vy / (ymax - ymin)) or 1
            dxy_rel = (vx / (xmax - xmin) / n * 0.25, vy / (ymax - ymin) / n * 0.25)
        tx = xy[0] + (xmax - xmin) * dxy_rel[0]
        ty = xy[1] + (ymax - ymin) * dxy_rel[1]
        tx = min(max(tx, xmin + (xmax - xmin) * 0.12), xmax - (xmax - xmin) * 0.12)
        ty = min(max(ty, ymin + (ymax - ymin) * 0.1), ymax - (ymax - ymin) * 0.1)
        self.ax.annotate(text, xy, xytext=(tx, ty), fontsize=fs, fontweight="bold", color=color, zorder=60,
                         ha="center", va="center",
                         arrowprops=dict(arrowstyle="->", color=color, lw=2),
                         bbox=dict(fc="white", ec=color, alpha=0.95))

    def save(self, path):
        self.fig.savefig(path, format="jpg", pil_kwargs={"quality": 88}, dpi=self.fig.dpi)
        plt.close(self.fig)
        return path


def draw_geom(ax, g, **kw):
    if g is None or g.is_empty:
        return
    gs = [g] if g.geom_type in ("Polygon", "LineString", "LinearRing") else list(getattr(g, "geoms", []))
    line_kw = {k: v for k, v in kw.items() if k in ("color", "linewidth", "zorder", "linestyle", "alpha")}
    for p in gs:
        if p.geom_type == "Polygon":
            if p.interiors:     # 구멍(제외지)은 비워서 그림
                rings = [np.array(p.exterior.coords)[:, :2]] + [np.array(h.coords)[:, :2] for h in p.interiors]
                verts = np.concatenate(rings)
                codes = np.concatenate([[MPath.MOVETO] + [MPath.LINETO] * (len(r) - 2) + [MPath.CLOSEPOLY]
                                        for r in rings])
                ax.add_patch(PathPatch(MPath(verts, codes), **kw))
            else:
                ax.add_patch(MPoly(np.array(p.exterior.coords)[:, :2], closed=True, **kw))
        elif p.geom_type in ("LineString", "LinearRing"):
            a = np.array(p.coords)[:, :2]
            ax.plot(a[:, 0], a[:, 1], **line_kw)
        elif hasattr(p, "geoms"):
            draw_geom(ax, p, **kw)


def draw_parcel(canvas: MapCanvas, parcel_web, label=True, fs=16, fill_alpha=0.10, style="halo"):
    ax = canvas.ax
    if style == "halo":
        draw_geom(ax, parcel_web, facecolor="none", edgecolor="white", linewidth=5.5, zorder=19)
    draw_geom(ax, parcel_web, facecolor=(1, 0, 0, fill_alpha), edgecolor="#e60000", linewidth=2.8, zorder=20)
    if label:
        c = parcel_web.representative_point()
        ax.annotate("대상지", (c.x, c.y), ha="center", va="center", fontsize=fs, fontweight="bold",
                    color="#e60000", zorder=30, path_effects=HALO)
