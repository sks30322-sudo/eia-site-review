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


def _tile_rgba(layer, z, ty, tx):
    """글자·도로 겹침 타일(Hybrid, 투명 PNG)."""
    f = config.cache_dir(f"tiles/{layer}/{z}") / f"{ty}_{tx}.img"
    try:
        if f.exists() and f.stat().st_size > 0:
            return Image.open(io.BytesIO(f.read_bytes())).convert("RGBA")
        data = vworld.fetch_tile(layer, z, ty, tx)
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        f.write_bytes(data)
        return im
    except Exception:
        return None


def basemap(xmin, ymin, xmax, ymax, layer="Base", minpx=1300, overlay=None):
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
    if overlay:                                           # 도로·지명·관공서 글자 겹침 (글자가 작아 한 줌 낮은 타일을 2배로)
        zo = z - 1
        ox0, ox1, oy0, oy1 = x0 // 2, x1 // 2, y0 // 2, y1 // 2
        ojobs = [(tx, ty) for tx in range(ox0, ox1 + 1) for ty in range(oy0, oy1 + 1)]
        with ThreadPoolExecutor(8) as ex:
            tops = list(ex.map(lambda j: _tile_rgba(overlay, zo, j[1], j[0]), ojobs))
        top = Image.new("RGBA", ((ox1 - ox0 + 1) * 256, (oy1 - oy0 + 1) * 256), (0, 0, 0, 0))
        for (tx, ty), im in zip(ojobs, tops):
            if im is not None:
                top.paste(im, ((tx - ox0) * 256, (ty - oy0) * 256))
        top = top.resize((top.width * 2, top.height * 2), Image.BICUBIC)
        base = img.convert("RGBA")
        base.alpha_composite(top, (0, 0), ((x0 - ox0 * 2) * 256, (y0 - oy0 * 2) * 256,
                                           (x0 - ox0 * 2) * 256 + W, (y0 - oy0 * 2) * 256 + H))
        img = base.convert("RGB")
    res = R0 / 2 ** z
    gx0 = x0 * 256 * res - ORIGIN
    gy1 = ORIGIN - y0 * 256 * res
    return img, (gx0, gx0 + W * res, gy1 - H * res, gy1), missing


# 검토서에 넣을 때 캡션 줄 수에 따라 도면 위아래가 각각 2% 안팎(최대 약 4.5%) 잘린다. 범례·방위표는 그만큼 안쪽에 둔다.
EDGE_SAFE = 0.035


class MapCanvas:
    """extent(3857), 종횡비, 배경 투명도로 도면 생성."""

    def __init__(self, center_web, width_m, aspect, layer="Base", alpha=0.6, lat=36.5, dpi=170, overlay=None):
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
        self.parcel_bounds = None
        self._callouts = []
        self.reserved = []          # 범례·글자가 피해야 할 화면 영역(픽셀) — 확대 상자 등
        img, ext, self.missing = basemap(xmin, ymin, xmax, ymax, layer, overlay=overlay)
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
        nx, ny = xmax - W * 0.05, ymax - H * (0.03 + 0.23 / self.fig.get_figheight())     # N 글자 높이 + 잘림 여유
        ax.annotate("", xy=(nx, ny), xytext=(nx, ny - H * 0.07),
                    arrowprops=dict(arrowstyle="-|>", color="black", lw=2), zorder=40)
        ax.text(nx, ny + H * 0.005, "N", ha="center", va="bottom", fontsize=13, fontweight="bold", zorder=40)._fixed = True
        if scale_m is None:
            target = W * self.k * 0.2
            scale_m = min([100, 200, 250, 500, 1000, 2000, 2500, 5000], key=lambda s: abs(s - target))
        L = scale_m / self.k
        x0, y0 = xmin + W * 0.03, ymin + H * 0.035
        ax.add_patch(Rectangle((x0, y0), L / 2, H * 0.008, fc="black", ec="black", zorder=40))
        ax.add_patch(Rectangle((x0 + L / 2, y0), L / 2, H * 0.008, fc="white", ec="black", zorder=40))
        lab = f"{scale_m / 1000:g} km" if scale_m >= 1000 else f"{scale_m} m"
        ax.text(x0 + L / 2, y0 + H * 0.014, lab, ha="center", va="bottom", fontsize=11, zorder=40,
                bbox=dict(fc="white", ec="none", alpha=0.7, pad=1))._fixed = True
        fixed = [self._data_rect(nx - W * 0.03, ny - H * 0.075, nx + W * 0.03, ny + H * 0.05),
                 self._data_rect(xmin + W * 0.02, ymin + H * 0.02, x0 + L + W * 0.02, y0 + H * 0.06)]
        if self.parcel_bounds:
            fixed.append(self._data_rect(*self.parcel_bounds))
        fixed += self.reserved
        leg = None
        if legend:
            kw = dict(fontsize=11, framealpha=0.95, title=legend_title, title_fontsize=12)
            kw.update(legend_kw or {})
            kw.setdefault("bbox_to_anchor", (0, EDGE_SAFE, 1, 1 - 2 * EDGE_SAFE))
            leg = self._place_legend(legend, kw, fixed)
        blocks = ([self._box(leg)] if leg else []) + fixed
        self._avoid_callouts(blocks)
        self._nudge_texts(blocks)
        return leg

    # ---- 겹침 회피 (범례·콜아웃·글자)
    def _renderer(self):
        return self.fig.canvas.get_renderer()

    def _data_rect(self, x0, y0, x1, y1):
        (a, b), (c, d) = self.ax.transData.transform([(x0, y0), (x1, y1)])
        return (min(a, c), min(b, d), max(a, c), max(b, d))

    def _box(self, artist, pad=0):
        bb = artist.get_window_extent(self._renderer())
        return (bb.x0 - pad, bb.y0 - pad, bb.x1 + pad, bb.y1 + pad)

    def _text_box(self, t):
        from matplotlib.text import Text
        bb = Text.get_window_extent(t, self._renderer())
        return (bb.x0 - 8, bb.y0 - 8, bb.x1 + 8, bb.y1 + 8)

    @staticmethod
    def _overlap(a, b):
        w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
        return w * h if w > 0 and h > 0 else 0.0

    def _texts(self, skip=()):
        return [self._text_box(t) for t in self.ax.texts if t.get_text().strip() and t not in skip]

    def _place_legend(self, handles, kw, fixed):
        """글자·대상지·방위·축척과 가장 덜 겹치는 모서리에 범례를 둔다(오른쪽 아래 우선)."""
        order = [kw.pop("loc")] if "loc" in kw else ["lower right", "upper left", "lower left", "upper right"]
        others = self._texts()
        best = None
        for loc in order:
            leg = self.ax.legend(handles=handles, loc=loc, **kw)
            leg.set_zorder(50)
            bb = self._box(leg)
            score = sum(self._overlap(bb, r) for r in others + fixed)
            if best is None or score < best[0]:
                best = (score, loc)
            if score == 0:
                break
        if best[1] != loc:
            leg = self.ax.legend(handles=handles, loc=best[1], **kw)
            leg.set_zorder(50)
        return leg

    def _nudge_texts(self, blocks):
        """범례·방위·축척과 겹친 이름표(저수지·하천 등)는 도면 안쪽으로 조금씩 민다."""
        xmin, xmax, ymin, ymax = self.extent
        cx, cy = (xmin + xmax) / 2, (ymin + ymax) / 2
        callouts = {a for a, _, _ in self._callouts}
        for t in list(self.ax.texts):
            if getattr(t, "_fixed", False) or t in callouts or not t.get_text().strip():
                continue
            x, y = t.get_position()
            for _ in range(20):
                if not any(self._overlap(self._text_box(t), r) for r in blocks):
                    break
                x += (cx - x) * 0.06
                y += (cy - y) * 0.06
                t.set_position((x, y))

    def _avoid_callouts(self, fixed):
        """범례·대상지·방위·축척·다른 글자와 겹치는 콜아웃은 겹치지 않는 자리로 옮긴다(직접 지정한 위치는 그대로)."""
        xmin, xmax, ymin, ymax = self.extent
        W, H = xmax - xmin, ymax - ymin
        area = self._data_rect(xmin, ymin, xmax, ymax)
        for ann, xy, manual in self._callouts:
            if manual:
                continue
            others = self._texts(skip=(ann,))
            bad = lambda bb: any(self._overlap(bb, r) for r in fixed + others)
            if not bad(self._text_box(ann)):
                continue
            cur = ann.xyann
            for rad in (0.24, 0.32, 0.17, 0.40):
                for ang in range(0, 360, 30):
                    ann.xyann = (xy[0] + W * rad * math.cos(math.radians(ang)),
                                 xy[1] + H * rad * math.sin(math.radians(ang)))
                    bb = self._text_box(ann)
                    if bb[0] > area[0] and bb[2] < area[2] and bb[1] > area[1] and bb[3] < area[3] and not bad(bb):
                        break
                else:
                    continue
                break
            else:
                ann.xyann = cur

    def inset(self, parcel_web, rect=(0.605, 0.035, 0.365, 0.235), layer="Satellite", fill=0.9):
        """대상지 확대 상자. rect=(x, y, 폭, 높이) 도면 비율(왼쪽 아래 기준). 대상지가 상자 폭·높이의 약 fill만큼 차도록 맞춘다."""
        fw, fh = self.fig.get_size_inches()
        box_aspect = (rect[2] * fw) / (rect[3] * fh)
        bx0, by0, bx1, by1 = parcel_web.bounds
        cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
        w = max((bx1 - bx0) / fill, (by1 - by0) / fill * box_aspect, 80 / self.k)    # 최소 폭 약 80m
        h = w / box_aspect
        ext = (cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2)
        ax = self.fig.add_axes(rect, zorder=45)
        img, iext, _ = basemap(ext[0], ext[2], ext[1], ext[3], layer, minpx=rect[2] * fw * self.fig.dpi * 1.2)
        ax.imshow(img, extent=iext, origin="upper", zorder=0, interpolation="bilinear")
        draw_geom(ax, parcel_web, facecolor="none", edgecolor="white", linewidth=5.0, zorder=19)
        draw_geom(ax, parcel_web, facecolor="none", edgecolor="#e60000", linewidth=2.6, zorder=20)
        ax.set_xlim(ext[0], ext[1])
        ax.set_ylim(ext[2], ext[3])
        ax.set_aspect("auto")
        ax.set_xticks([]); ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_edgecolor("white"); sp.set_linewidth(3.0)
        # 흰 테두리 바깥 검은 선
        self.ax.add_patch(Rectangle(self.rel(rect[0], rect[1]), (self.extent[1] - self.extent[0]) * rect[2],
                                    (self.extent[3] - self.extent[2]) * rect[3], fc="none", ec="black",
                                    lw=1.2, zorder=44, transform=self.ax.transData))
        W, H = self.fig.bbox.width, self.fig.bbox.height
        self.reserved.append((rect[0] * W - 10, rect[1] * H - 10, (rect[0] + rect[2]) * W + 10, (rect[1] + rect[3]) * H + 10))
        return ax

    def callout(self, text, xy, dxy_rel=None, color="#0d1b5e", fs=13, away_from=None):
        """dxy_rel=(dx,dy) 지도 폭/높이 비율. None이면 away_from(대상지 중심) 반대 방향으로 자동 배치."""
        manual = dxy_rel is not None and None not in dxy_rel
        xmin, xmax, ymin, ymax = self.extent
        if dxy_rel is None or None in dxy_rel:
            vx, vy = (xy[0] - away_from[0], xy[1] - away_from[1]) if away_from else (-1, 1)
            n = math.hypot(vx / (xmax - xmin), vy / (ymax - ymin)) or 1
            dxy_rel = (vx / (xmax - xmin) / n * 0.25, vy / (ymax - ymin) / n * 0.25)
        tx = xy[0] + (xmax - xmin) * dxy_rel[0]
        ty = xy[1] + (ymax - ymin) * dxy_rel[1]
        tx = min(max(tx, xmin + (xmax - xmin) * 0.12), xmax - (xmax - xmin) * 0.12)
        ty = min(max(ty, ymin + (ymax - ymin) * 0.1), ymax - (ymax - ymin) * 0.1)
        ann = self.ax.annotate(text, xy, xytext=(tx, ty), fontsize=fs, fontweight="bold", color=color, zorder=60,
                               ha="center", va="center",
                               arrowprops=dict(arrowstyle="->", color=color, lw=2),
                               bbox=dict(fc="white", ec=color, alpha=0.95))
        self._callouts.append((ann, xy, manual))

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


def draw_parcel(canvas: MapCanvas, parcel_web, fill_alpha=0.0, style="halo"):
    """대상지 경계. 도면 안에는 글자를 넣지 않는다(이름은 범례에만 표기)."""
    ax = canvas.ax
    canvas.parcel_bounds = tuple(parcel_web.bounds)
    if style == "halo":
        draw_geom(ax, parcel_web, facecolor="none", edgecolor="white", linewidth=5.5, zorder=19)
    draw_geom(ax, parcel_web, facecolor=(1, 0, 0, fill_alpha), edgecolor="#e60000", linewidth=2.8, zorder=20)
