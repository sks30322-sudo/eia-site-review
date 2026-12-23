"""양식 hwpx 채우기 (기존 build.py 일반화).

- 문단 인덱스 하드코딩 대신 제목 텍스트 앵커로 표를 찾는다.
- 텍스트 변경 문단은 linesegarray를 다시 계산하고, 같은 셀 뒤 문단 이동·셀/표 높이를 보정한다.
- 그림은 pic 요소를 새 이미지로 재지정(orgSz/curSz/imgRect/imgClip/imgDim 갱신).
"""
from __future__ import annotations

import copy
import os
import random
import re
import zipfile
from pathlib import Path

from lxml import etree
from PIL import Image

from .. import config, layout
from .fit import RATIO_STEPS, SPACING_STEPS, Fitter

NS_HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
NS_HC = "http://www.hancom.co.kr/hwpml/2011/core"
NS_HH = "http://www.hancom.co.kr/hwpml/2011/head"
HP = "{%s}" % NS_HP
HC = "{%s}" % NS_HC
HH = "{%s}" % NS_HH

BLACK, RED = "#000000", "#FF0000"
OUTER_LINE = "0.4 mm"                       # 표 바깥 선 굵기 (작성예시 기준)
# 붉은 글씨로 강조할 문구: '확인 필요'가 들어간 구절(앞쪽 쉼표·괄호·콜론 이후부터 '필요'까지)
EMPH = re.compile(r"확인\s*필요")
EMPH_DELIMS = ",(:)（）"

# 그림 규격 (hwpunit)
PIC_W = 44000
MAXH = {"loc": 59500, "eco": 56500}
MAXH_DEFAULT = 23500

# 공통 앵커 (제목 문단 텍스트 일부)
ANCHORS = {
    "summary_box": "◎ 주요 환경검토 내용 및 종합분석",
    "summary_table": "∎ 입지검토 종합",
    "check1": "① ",          # 1장 ①②③ (육상태양광 2장 ①② 보다 앞에 있으므로 첫 번째가 1장)
    "check2": "② ",
    "check3": "③ ",
    "golf1": "2. 골프장의 중점",
    "golf2": "3. 골프장의 입지기준",
    "solar_avoid": "① 입지를 회피해야 할 지역",
    "solar_careful": "② 입지의 신중한 검토 필요지역",
}
# 사업 유형별 양식 구성: 지도·캡션 위치 = (제목 문단 텍스트, 그 뒤 n번째 표)
PROFILES = {
    "golf": {
        "maps": {"loc": ("◎ 대상지 위치도", 0), "eco": ("∎ 생태자연도 현황", 0),
                 "forest_type": ("∎ 대상지 임상도 현황", 0), "forest_age": ("∎ 대상지 영급 현황", 0),
                 "ridge": ("∎ 대상지 주변 산줄기 현황", 0), "slope": ("∎ 경사도분석", 0),
                 "basin": ("∎ 수질오염총량단위유역 현황", 0), "water": ("∎ 대상지 주변 수계 현황", 0)},
        "summary": "box", "page_start": {"loc", "eco", "forest_type", "ridge", "basin"},
    },
    "general": {
        "maps": {"loc": ("∎ 대상지 위치도", 0), "eco": ("◎ 생태자연도 현황", 0),
                 "forest_type": ("◎ 임상도 현황", 0), "forest_age": ("◎ 임상도 현황", 1),
                 "ridge": ("∎ 대상지 주변 산줄기 현황", 0), "slope": ("∎ 경사도분석 결과", 0),
                 "basin": ("∎ 수질오염총량단위유역 현황", 0), "water": ("∎ 주변 수계도", 0)},
        "summary": "review", "page_start": {"loc", "eco", "forest_type", "ridge", "basin"},
    },
    "solar": {
        "maps": {"eco": ("◎ 대상지 생태자연도 현황", 0), "forest_age": ("◎ 대상지 영급 현황", 0),
                 "landslide": ("◎ 대상지 산사태위험지 현황", 0), "ridge": ("◎ 대상지 주변 산줄기 현황", 0),
                 "census": ("◎ 대상지 주변 겨울철조류동시센서스지역 현황", 0), "slope": ("◎ 경사도 현황", 0)},
        "summary": "review", "page_start": {"eco", "forest_age", "ridge", "slope"},
    },
}


def norm(s: str) -> str:
    """라벨 비교용: 공백·가운뎃점 제거 ('생태·자연도 1등급' == '생태자연도 1등급')."""
    return re.sub(r"[\s·・‧ㆍ]", "", s or "")
# 양식 예시 문구 잔존 검사: 양식 원본의 표지·개요·캡션·①표에서 지명·수치 토큰을 자동 추출
_PLACE = re.compile(r"[가-힣]+(?:[남북]도|시|군|구|읍|면|리|동|천|강|맥)$|^[가-힣]+[A-Z]$|\d")
_STOP = {"이격거리", "유하거리", "거리", "지방하천", "국가하천", "소하천", "하천", "산줄기", "지맥", "정맥"}


def template_tokens(d: "HwpxReport", profile: dict) -> set[str]:
    """양식(작성예시) 원본의 '값' 칸에서 지명·수치 토큰 추출 → 결과물에 남으면 경고."""
    texts, labels = [], []

    def value_cols(t):
        allc = d.cells(t)
        for r, c, tc in allc:
            last = max(cc for rr, cc, _ in allc if rr == r)
            (texts if c == last and r > 0 else labels).append(txt(tc))

    def safe(fn):
        try:
            fn()
        except KeyError:
            pass
    safe(lambda: texts.append(txt(d.title_table())))
    safe(lambda: value_cols(d.tbl_containing("위 치")))
    safe(lambda: value_cols(d.summary_ox_table()))
    safe(lambda: value_cols(d.tbl_containing("검토결과")))
    for anchor, n in profile["maps"].values():
        safe(lambda a=anchor, n=n: texts.append(txt(d.cell(d.tbl_after(a, n)[0], 1, 0))))
    for key in ("check1", "check2", "check3", "solar_avoid", "solar_careful"):
        safe(lambda k=key: value_cols(d.tbl_after(k)[0]))
    # 값 칸을 뺀 양식 전체 글(항목명·법령 문구 등)에 있는 단어는 예시 값이 아니므로 제외
    rest = txt(d.root)
    for t in texts:
        if t:
            rest = rest.replace(t, " ", 1)
    label_txt = " ".join(labels) + " " + rest
    toks = set()
    for t in texts:
        for w in re.split(r"[\s(),·․‣“”\"'%:※/]+", t):
            w = w.strip()
            if (len(w) >= 2 and _PLACE.search(w) and w not in label_txt and w not in _STOP and "°" not in w
                    and not re.fullmatch(r"[\d.,~]+|\d+[가-힣]{1,2}", w)):
                toks.add(w)
    return toks


def txt(e) -> str:
    return "".join(t.text or "" for t in e.iter(HP + "t"))


class HwpxReport:
    def __init__(self, template: str | Path):
        self.template = str(template)
        self.z = zipfile.ZipFile(self.template)
        self.root = etree.fromstring(self.z.read("Contents/section0.xml"))
        self.kids = list(self.root)
        self.header = etree.fromstring(self.z.read("Contents/header.xml"))
        self._charprs = {e.get("id"): e for e in self.header.iter(HH + "charPr")}
        self._color_cache: dict[tuple, str] = {}
        self._border_cache: dict[tuple, str] = {}
        self.header_changed = False
        self.fit_targets: list = []           # 한 쪽에 맞출 표
        self.summary_tables: list = []        # 1쪽(개요·종합분석·입지검토 종합)에 모을 표
        self.cover_base = None                # (표지 제목 표, 양식 표 높이, 양식 제목 계산 높이)
        self.fit_log: list[str] = []
        self.modified: list = []          # 텍스트 변경 문단
        self.pic_paras: list = []         # (문단, 높이)
        self.new_images: dict[str, str] = {}
        self.warnings: list[str] = []
        self._next_img = 1 + max(int(m) for m in re.findall(r'id="image(\d+)"',
                                                             self.z.read("Contents/content.hpf").decode("utf8")))

    # ------------------------------------------------------------ 탐색
    def find(self, needle: str, start: int = 0) -> int:
        for i in range(start, len(self.kids)):
            if needle in txt(self.kids[i]):
                return i
        raise KeyError(f"양식에서 '{needle.strip()}' 문단을 찾을 수 없음")

    def tbl_after(self, key_or_text: str, nth: int = 0):
        """앵커 문단 뒤 nth번째 표 (앵커 문단 자체가 표를 포함하지 않으면 다음 표부터)."""
        needle = ANCHORS.get(key_or_text, key_or_text)
        i = self.find(needle)
        n = 0
        for j in range(i, len(self.kids)):
            t = next(self.kids[j].iter(HP + "tbl"), None)
            if t is not None and (j > i or needle not in txt(t)):
                if n == nth:
                    return t, j
                n += 1
        raise KeyError(f"'{needle.strip()}' 뒤에 표가 없음")

    def tbl_containing(self, needle: str):
        for k in self.kids:
            for t in k.iter(HP + "tbl"):
                if needle in txt(t):
                    return t
        raise KeyError(needle)

    def title_table(self):
        """표지 제목 표 (문서의 첫 표)."""
        for k in self.kids:
            t = next(k.iter(HP + "tbl"), None)
            if t is not None:
                return t
        raise KeyError("표지 표")

    def summary_ox_table(self):
        """'항목 | 해당여부 | 내용/비고' 종합 O/X 표."""
        for k in self.kids:
            for t in k.iter(HP + "tbl"):
                cs = self.cells(t)
                if cs and norm(txt(cs[0][2])) == "항목" and "해당여부" in norm(txt(t))[:30]:
                    return t
        raise KeyError("입지검토 종합 O/X 표")

    @staticmethod
    def cells(tbl):
        """표의 직접 셀만 (중첩 표 제외)."""
        out = []
        for tr in tbl.findall(HP + "tr"):
            for tc in tr.findall(HP + "tc"):
                a = tc.find(HP + "cellAddr")
                out.append((int(a.get("rowAddr")), int(a.get("colAddr")), tc))
        return out

    def cell(self, tbl, r, c):
        for rr, cc, tc in self.cells(tbl):
            if rr == r and cc == c:
                return tc
        raise KeyError(f"cell {r},{c}")

    # ------------------------------------------------------------ 텍스트
    def set_p_text(self, p, text: str):
        if p not in self.modified:
            self.modified.append(p)
        ts = list(p.iter(HP + "t"))
        if not ts:
            run = p.find(HP + "run")
            if run is None:
                raise ValueError("run 없음")
            ts = [etree.SubElement(run, HP + "t")]
        ts[0].text = text
        for t in ts[1:]:
            t.text = ""

    def set_cell(self, tbl, r, c, lines):
        tc = self.cell(tbl, r, c)
        ps = tc.findall(".//" + HP + "p")
        if isinstance(lines, str):
            lines = [lines]
        lines = list(lines) or [""]
        while len(ps) < len(lines):
            n = copy.deepcopy(ps[-1])
            ps[-1].addnext(n)
            ps = tc.findall(".//" + HP + "p")
        for k, p in enumerate(ps):
            if k < len(lines):
                self.set_p_text(p, lines[k])
            else:
                p.getparent().remove(p)

    def set_slots(self, tbl, r, c, slots: list[str]):
        """비어있지 않은 문단만 순서대로 교체(빈 줄 정렬 유지). 줄 수가 늘면 뒤의 빈 문단을 그만큼 제거."""
        tc = self.cell(tbl, r, c)
        ps = tc.findall(".//" + HP + "p")
        filled = [p for p in ps if txt(p).strip()]
        for k, p in enumerate(filled):
            if k < len(slots):
                self.set_p_text(p, slots[k])
                extra = self._line_count(p) - self._seg_count(p)
                nxt = p.getnext()
                while extra > 0 and nxt is not None and not txt(nxt).strip():
                    rm, nxt = nxt, nxt.getnext()
                    rm.getparent().remove(rm)
                    extra -= 1
            else:
                self.set_p_text(p, "")
        if len(slots) > len(filled):
            self.warnings.append(f"슬롯 초과: {len(slots) - len(filled)}개 문구 누락 (r{r}c{c})")

    def set_by_label(self, tbl, label: str, value, col: int = -1, warn: bool = True) -> bool:
        """label을 포함하는 셀 중 텍스트가 가장 짧은 셀(=해당 항목 행)의 마지막 열에 값 기입.
        비교는 공백·가운뎃점을 무시한다. 양식에 없는 항목은 warn=False면 조용히 넘어간다."""
        allc = self.cells(tbl)
        cands = []
        key = norm(label)
        for r, c, tc in allc:
            t = norm(txt(tc))
            if key in t:
                row = [x for x in allc if x[0] == r]
                target = row[-1] if col == -1 else [x for x in row if x[1] == col][0]
                if target[2] is not tc:
                    cands.append((len(t), target))
        if not cands:
            if warn:
                self.warnings.append(f"라벨 없음: {label[:40]}")
            return False
        target = min(cands, key=lambda x: x[0])[1]
        self.set_cell(tbl, target[0], target[1], value)
        return True

    # ------------------------------------------------------------ 종합분석 박스 (행 가변)
    def set_box(self, tbl, blocks: list[dict]):
        """blocks=[{'head':..., 'body':[...]}]. 양식 0행(제목)/1행(본문) 스타일을 복제."""
        trs = tbl.findall(HP + "tr")
        head_t, body_t = copy.deepcopy(trs[0]), copy.deepcopy(trs[1])
        anchor_idx = list(tbl).index(trs[0])
        for tr in trs:
            tbl.remove(tr)
        rows = []
        for b in blocks:
            for tpl, val in ((head_t, [b.get("head", "")]), (body_t, b.get("body") or [""])):
                tr = copy.deepcopy(tpl)
                rows.append((tr, val))
        for n, (tr, val) in enumerate(rows):
            tbl.insert(anchor_idx + n, tr)
            tc = tr.find(HP + "tc")
            tc.find(HP + "cellAddr").set("rowAddr", str(n))
        tbl.set("rowCnt", str(len(rows)))
        for n, (tr, val) in enumerate(rows):
            self.set_cell(tbl, n, 0, val)
        self.unify_borders(tbl, inner="0.1 mm")
        self._fix_tbl_height(tbl)

    # ------------------------------------------------------------ 선 굵기
    def border_id(self, bid: str, widths: dict) -> str:
        """테두리 모양 bid 에서 widths={'left': '0.4 mm', …} 만 바꾼 테두리 모양 id (없으면 복제해 추가)."""
        fills = {e.get("id"): e for e in self.header.iter(HH + "borderFill")}
        base = fills[bid]
        todo = {k: w for k, w in widths.items()
                if (base.find(f"{HH}{k}Border").get("type"), base.find(f"{HH}{k}Border").get("width")) != ("SOLID", w)}
        if not todo:
            return bid
        key = (bid, tuple(sorted(todo.items())))
        if key not in self._border_cache:
            new = copy.deepcopy(base)
            nid = str(max(int(i) for i in fills) + 1)
            new.set("id", nid)
            for k, w in todo.items():
                e = new.find(f"{HH}{k}Border")
                e.set("type", "SOLID")
                e.set("width", w)
            props = base.getparent()
            props.append(new)
            props.set("itemCnt", str(len(props.findall(HH + "borderFill"))))
            self._border_cache[key] = nid
            self.header_changed = True
        return self._border_cache[key]

    def unify_borders(self, tbl, inner: str, outer: str = OUTER_LINE, head: str | None = None):
        """바깥 선은 outer, 안쪽 선은 모두 inner 로 통일한다. head = 머리글 행(0행) 아래 선만 따로 지정."""
        rows, cols = int(tbl.get("rowCnt")), int(tbl.get("colCnt"))
        for r, c, tc in self.cells(tbl):
            sp = tc.find(HP + "cellSpan")
            r2, c2 = r + int(sp.get("rowSpan")), c + int(sp.get("colSpan"))
            w = {"left": outer if c == 0 else inner, "right": outer if c2 == cols else inner,
                 "top": outer if r == 0 else inner, "bottom": outer if r2 == rows else inner}
            if head and r == 1:
                w["top"] = head
            if head and r2 == 1:
                w["bottom"] = head
            tc.set("borderFillIDRef", self.border_id(tc.get("borderFillIDRef"), w))

    # ------------------------------------------------------------ 그림
    def _new_img_id(self) -> str:
        i = f"image{self._next_img}"
        self._next_img += 1
        return i

    def retarget_pic(self, pic, jpg: str, box_w: int, box_h: int) -> int:
        """그림을 상자(box_w×box_h) 크기 그대로 넣는다. 이미지 비율이 다르면 가운데를 기준으로 잘라 채운다."""
        im = Image.open(jpg)
        Wd, Ht = int(box_w), int(box_h)
        iw, ih = im.width, im.height
        if iw / ih > Wd / Ht:                       # 이미지가 더 넓음 → 좌우 잘라냄
            crop_w, crop_h = ih * Wd / Ht, ih
        else:                                       # 이미지가 더 높음 → 위아래 잘라냄
            crop_w, crop_h = iw, iw * Ht / Wd
        cl, ct = (iw - crop_w) / 2, (ih - crop_h) / 2

        def sa(tag, **kw):
            e = pic.find(HP + tag)
            for k, v in kw.items():
                e.set(k, str(v))
        sa("orgSz", width=Wd, height=Ht)
        sa("curSz", width=Wd, height=Ht)
        rot = pic.find(HP + "rotationInfo")
        rot.set("centerX", str(Wd // 2))
        rot.set("centerY", str(Ht // 2))
        for ch in pic.find(HP + "renderingInfo"):
            tg = etree.QName(ch).localname
            if tg == "transMatrix":
                ch.set("e3", "0")
                ch.set("e6", "0")
            if tg == "scaMatrix":
                for a, v in (("e1", "1"), ("e5", "1"), ("e3", "0"), ("e6", "0")):
                    ch.set(a, v)
        for ch in pic.find(HP + "imgRect"):
            n = etree.QName(ch).localname
            x, y = {"pt0": (0, 0), "pt1": (Wd, 0), "pt2": (Wd, Ht), "pt3": (0, Ht)}[n]
            ch.set("x", str(x))
            ch.set("y", str(y))
        DW, DH = iw * 75, ih * 75
        sa("imgClip", left=int(cl * 75), right=int((cl + crop_w) * 75), top=int(ct * 75),
           bottom=int((ct + crop_h) * 75))
        sa("imgDim", dimwidth=DW, dimheight=DH)
        om = pic.find(HP + "outMargin")              # 그림 바깥 여백 0
        if om is not None:
            for a in ("left", "right", "top", "bottom"):
                om.set(a, "0")
        nid = self._new_img_id()
        pic.find(HC + "img").set("binaryItemIDRef", nid)
        sa("sz", width=Wd, height=Ht)
        pos = pic.find(HP + "pos")
        pos.set("treatAsChar", "1")
        pos.set("vertOffset", "0")
        pos.set("horzOffset", "0")
        off = pic.find(HP + "offset")
        off.set("x", "0")
        off.set("y", "0")
        sc = pic.find(HP + "shapeComment")
        if sc is not None:
            sc.text = "지도 이미지: " + os.path.basename(jpg)
        self.new_images[nid] = jpg
        return Ht

    def set_image(self, key: str, jpg: str, donor_pic_para=None, anchor=("", 0), solo=False):
        """앵커 뒤 표 (0,0) 셀의 그림 교체. 그림이 없으면 donor 문단을 복제해 넣는다.
        셀에 그림이 여러 개면(예시의 범례 그림 등) 첫 그림만 남기고 나머지는 지운다."""
        tbl, j = self.tbl_after(*anchor)
        pics = list(self.cell(tbl, 0, 0).iter(HP + "pic"))
        keep = pics[0] if pics else None
        # 예시의 범례 그림 등 다른 그림 제거 (표 안 + 표를 담은 문단에 떠 있는 그림)
        for extra in list(self.kids[j].iter(HP + "pic")):
            if extra is not keep:
                extra.getparent().remove(extra)
        pic = keep
        if pic is None:
            if donor_pic_para is None:
                self.warnings.append(f"{key}: 그림 자리 없음")
                return
            tc = self.cell(tbl, 0, 0)
            p0 = tc.find(".//" + HP + "p")
            newp = copy.deepcopy(donor_pic_para)
            pic = next(newp.iter(HP + "pic"))
            pic.set("id", str(random.randint(10 ** 9, 2 * 10 ** 9)))
            pic.set("instid", str(random.randint(10 ** 8, 10 ** 9)))
            p0.addprevious(newp)
            p0.getparent().remove(p0)
        tc0 = sorted(self.cells(tbl), key=lambda x: x[0])[0][2]
        box_w = int(tc0.find(HP + "cellSz").get("width"))
        mar = tc0.find(HP + "cellMargin")
        if mar is not None:                           # 그림 칸 안쪽 여백 0
            for a in ("left", "right", "top", "bottom"):
                mar.set(a, "0")
        ht = self.retarget_pic(pic, jpg, box_w, self.box_height(key, anchor, tbl, solo))
        p = pic.getparent().getparent()
        self.pic_paras.append((p, ht))
        tc0.find(HP + "cellSz").set("height", str(ht))
        self._fix_tbl_height(tbl)

    def _cell_margin(self, tc, tbl=None) -> int:
        """셀 위+아래 안쪽 여백 (hasMargin=0 이면 표 기본 안쪽 여백)."""
        if tc.get("hasMargin") == "1" and tc.find(HP + "cellMargin") is not None:
            m = tc.find(HP + "cellMargin")
        else:
            t = tbl if tbl is not None else next(a for a in tc.iterancestors() if a.tag == HP + "tbl")
            m = t.find(HP + "inMargin")
        return (int(m.get("top", 0)) + int(m.get("bottom", 0))) if m is not None else 282

    def _cell_need(self, tc, tbl=None) -> int:
        """셀 내용에 필요한 높이 추정."""
        cur = 0
        for p in tc.find(HP + "subList").findall(HP + "p"):
            inner = next(p.iter(HP + "tbl"), None)
            if inner is not None:
                cur += int(inner.find(HP + "sz").get("height")) + 300
                continue
            la = p.find(HP + "linesegarray")
            segs = la.findall(HP + "lineseg") if la is not None else []
            step = (int(segs[0].get("vertsize")) + int(segs[0].get("spacing"))) if segs else 1600
            cur += self._line_count(p) * step
        return cur + self._cell_margin(tc, tbl) + 150

    def box_height(self, key: str, anchor, tbl, solo=False) -> int:
        """그림 상자 높이: 생태자연도 = 한 쪽, 위치도 = 한 쪽(캡션 없음), 그 외 = 한 쪽에 2개.
        양식의 실제 제목·캡션 높이를 빼서 계산한다."""
        text, nth = anchor
        head_h = self._kid_height(self.kids[self.find(text)]) if nth == 0 else 0
        cap_h = 0
        for r, c, tc in self.cells(tbl):
            if r >= 1:
                cap_h = max(cap_h, max(int(tc.find(HP + "cellSz").get("height")), self._cell_need(tc, tbl)))
        F = layout.FUDGE
        if key in ("eco", "loc"):
            return layout.BODY_H - head_h - cap_h - F
        if solo:          # 쪽에 혼자 있는 도면(경사도+면적표 등): 지도를 자르지 않고 그린 비율 그대로
            return min(layout.HALF_H, layout.BODY_H - head_h - cap_h - F)
        return (layout.BODY_H - 2 * F) // 2 - layout.HEAD - cap_h

    def prune_empty_before(self, text: str):
        """제목 문단 앞의 빈 문단 제거 (도면 사이·쪽 끝 빈 줄이 넘쳐 빈 쪽이 생기는 것 방지)."""
        try:
            i = self.find(text)
        except KeyError:
            return
        j = i - 1
        while j > 0:
            k = self.kids[j]
            if txt(k).strip() or any(e.tag in (HP + "tbl", HP + "pic", HP + "ctrl", HP + "secPr")
                                     for e in k.iter()):
                break
            self.root.remove(k)
            j -= 1
        self.kids = list(self.root)

    # ------------------------------------------------------------ 1. 용도지역 현황
    ZONING_HEAD = "1. 용도지역 현황"

    def _bullet_style(self):
        """'중점검토' 표 값 칸의 '○ ' 문단 서식 (paraPrIDRef, charPrIDRef). 없으면 None."""
        try:
            t, _ = self.tbl_after("check1")
        except KeyError:
            return None
        for r, c, tc in self.cells(t):
            for q in tc.iter(HP + "p"):
                if txt(q).strip().startswith("○") and q.find(HP + "run") is not None:
                    return q.get("paraPrIDRef"), q.find(HP + "run").get("charPrIDRef")
        return None

    def _insert_zoning_block(self, at: int):
        """양식 자신의 제목 문단과 '검토대상지의 개요' 표를 복제해 '1. 용도지역 현황' 제목+표(그림 행 포함)를 만든다.
        양식마다 글꼴·음영 번호가 달라서 다른 양식의 서식을 가져오지 않고 같은 양식의 것을 쓴다."""
        head = copy.deepcopy(self.kids[at])
        self.set_p_text(head, self.ZONING_HEAD)
        head.set("pageBreak", "1")
        src = next(k for k in self.kids if next(k.iter(HP + "tbl"), None) is not None and "위 치" in txt(k)
                   and next(k.iter(HP + "tbl")).get("colCnt") == "2")
        body = copy.deepcopy(src)
        tbl = next(body.iter(HP + "tbl"))
        for e in body.iter(HP + "tbl", HP + "pic"):
            e.set("id", str(random.randint(10 ** 9, 2 * 10 ** 9)))
        trs = tbl.findall(HP + "tr")
        while len(trs) > 3:                                       # 위치·규모(·용도지역) 중 두 행만 쓴다
            tbl.remove(trs.pop(-1))
        last = copy.deepcopy(trs[-1])                             # 그림 행: 값 칸을 두 칸 폭으로
        tcs = last.findall(HP + "tc")
        last.remove(tcs[0])
        tc = tcs[1]
        width = sum(int(t.find(HP + "cellSz").get("width")) for t in tcs)
        tc.find(HP + "cellAddr").set("colAddr", "0")
        tc.find(HP + "cellAddr").set("rowAddr", "3")
        tc.find(HP + "cellSpan").set("colSpan", "2")
        tc.find(HP + "cellSz").set("width", str(width))
        sub = tc.find(HP + "subList")
        for extra in sub.findall(HP + "p")[1:]:
            sub.remove(extra)
        tbl.append(last)
        tbl.set("rowCnt", "4")
        rows = tbl.findall(HP + "tr")
        for r, tr in enumerate(rows[:3]):                         # 주소 행 번호 정리
            for t in tr.findall(HP + "tc"):
                t.find(HP + "cellAddr").set("rowAddr", str(r))
        # 제목·표 머리글
        cells = {(int(t.find(HP + "cellAddr").get("rowAddr")), int(t.find(HP + "cellAddr").get("colAddr"))): t
                 for t in tbl.iter(HP + "tc")}
        for key, lines in (((0, 0), ["구  분"]), ((0, 1), ["관 련 내 용"]),
                           ((1, 0), ["국계법에 따른", "지역지구"]), ((2, 0), ["다른 법령에 따른", "지역지구"]),
                           ((1, 1), [""]), ((2, 1), [""])):
            tcx = cells[key]
            ps = tcx.find(HP + "subList").findall(HP + "p")
            while len(ps) < len(lines):
                ps[-1].addnext(copy.deepcopy(ps[-1]))
                ps = tcx.find(HP + "subList").findall(HP + "p")
            for q in ps[len(lines):]:
                q.getparent().remove(q)
            for q, ln in zip(ps, lines):
                self.set_p_text(q, ln)
            if key[1] == 0 and key[0] > 0:                        # 라벨 칸: 균등배분 대신 머리글과 같은 가운데 정렬
                hp = cells[(0, 0)].find(HP + "subList").find(HP + "p").get("paraPrIDRef")
                for q in ps:
                    q.set("paraPrIDRef", hp)
        self.unify_borders(tbl, inner="0.12 mm", head="0.5 mm")   # 개요 표와 같은 굵기 (머리글 아래 0.5)
        anchor = self.kids[at]
        anchor.addprevious(head)
        anchor.addprevious(body)
        for k in self.kids[at:]:                                  # 번호 제목 +1 (1.→2. …)
            m = re.match(r"(\s*)(\d)(\.\s.*)", txt(k), re.S)
            if m and k.get("styleIDRef") == "17":
                self.set_p_text(k, f"{m.group(1)}{int(m.group(2)) + 1}{m.group(3)}")

    def add_zoning(self, zc: dict, jpg: str | None, donor, redraw=None):
        """'1. 용도지역 현황' 표를 채운다. 양식에 없으면(골프장 양식) 위치도 다음, '1. 중점검토' 앞에 끼워 넣고
        뒤의 번호 제목(1.→2. …)을 하나씩 올린다. donor: 그림 문단(양식에 그림 칸이 없을 때 복제).
        redraw(비율) → 새 지도 경로: 칸 높이가 지역지구 줄 수에 따라 달라지므로, 비율이 다르면 자르지 않고 다시 그린다."""
        try:
            hi = self.find(self.ZONING_HEAD)
        except KeyError:
            try:
                at = next(i for i, k in enumerate(self.kids)
                          if re.match(r"\s*1\.\s*중점검토", txt(k)) and k.get("styleIDRef") == "17")
            except StopIteration:
                self.warnings.append("용도지역 현황: 끼워 넣을 위치('1. 중점검토')를 양식에서 찾지 못함")
                return
            self._insert_zoning_block(at)
            self.kids = list(self.root)
            hi = self.find(self.ZONING_HEAD)
        head = self.kids[hi]
        tbl = next(t for k in self.kids[hi + 1:hi + 3] for t in k.iter(HP + "tbl"))
        rows = {}
        for r, c, tc in self.cells(tbl):
            if c == 0 and "국계법" in txt(tc):
                rows["nat"] = r
            elif c == 0 and "다른 법령" in txt(tc):
                rows["oth"] = r
        if len(rows) < 2:
            self.warnings.append("용도지역 현황: 표에서 '국계법'·'다른 법령' 행을 찾지 못함")
            return
        self.set_cell(tbl, rows["nat"], 1, zc.get("national") or ["○ 해당없음"])
        self.set_cell(tbl, rows["oth"], 1, zc.get("other") or ["○ 해당없음"])
        st = self._bullet_style()
        if st:                                                    # 중점검토 표의 '○ ' 문단 글꼴·정렬(양쪽 맞춤·내어쓰기)
            for r in (rows["nat"], rows["oth"]):
                for q in self.cell(tbl, r, 1).iter(HP + "p"):
                    q.set("paraPrIDRef", st[0])
                    for run in q.findall(HP + "run"):
                        run.set("charPrIDRef", st[1])
        pr = max(r for r, _, _ in self.cells(tbl))                    # 그림 행 = 마지막 행
        for r in (rows["nat"], rows["oth"]):                          # 예시 양식의 큰 행 높이 대신 내용만큼
            need = max(self._cell_need(t2, tbl) for rr, c, t2 in self.cells(tbl) if rr == r)
            for rr, c, t2 in self.cells(tbl):
                if rr == r:
                    t2.find(HP + "cellSz").set("height", str(need))
        tc = self.cell(tbl, pr, 0)
        if not jpg or not os.path.exists(jpg):
            self.warnings.append("지도 없음: zoning")
            return
        pic = next(tc.iter(HP + "pic"), None)
        if pic is None:
            if donor is None:
                self.warnings.append("zoning: 그림 자리 없음")
                return
            newp = copy.deepcopy(donor)
            pic = next(newp.iter(HP + "pic"))
            pic.set("id", str(random.randint(10 ** 9, 2 * 10 ** 9)))
            pic.set("instid", str(random.randint(10 ** 8, 10 ** 9)))
            p0 = tc.find(".//" + HP + "p")
            p0.addprevious(newp)
            p0.getparent().remove(p0)
        else:
            for extra in list(tc.iter(HP + "pic"))[1:]:
                extra.getparent().remove(extra)
        top = 0
        for r in range(pr):                                           # 그림 위 행들의 높이
            top += max(max(int(t2.find(HP + "cellSz").get("height")), self._cell_need(t2, tbl))
                       for rr, c, t2 in self.cells(tbl) if rr == r)
        avail = layout.BODY_H - self._kid_height(head) - top - layout.FUDGE - layout.SAFE
        ht_ = max(12000, min(layout.ZONING_H, avail))
        if avail < 20000:
            self.warnings.append(f"용도지역 현황: 지역지구 줄이 많아 지도 칸이 작아졌습니다({avail // 283}mm). 문구를 줄이세요")
        mar = tc.find(HP + "cellMargin")
        if mar is not None:
            for a in ("left", "right", "top", "bottom"):
                mar.set(a, "0")
        box_w = int(tc.find(HP + "cellSz").get("width"))
        with Image.open(jpg) as im:
            ratio = im.width / im.height
        if redraw and abs(ratio / (box_w / ht_) - 1) > 0.02:
            try:
                jpg = redraw(box_w / ht_)
            except Exception as e:
                self.warnings.append("용도지역도를 칸 크기에 맞춰 다시 그리지 못해 지도 가장자리(방위표·범례)가 잘렸을 수 있습니다: "
                                     + config.mask(str(e))[:120])
        ht = self.retarget_pic(pic, jpg, box_w, ht_)
        self.pic_paras.append((pic.getparent().getparent(), ht))
        tc.find(HP + "cellSz").set("height", str(ht))
        self._fix_tbl_height(tbl)

    def pic_para(self, anchor):
        tbl, _ = self.tbl_after(*anchor)
        pic = next(tbl.iter(HP + "pic"), None)
        return None if pic is None else pic.getparent().getparent()

    def set_nested_table(self, outer, rows: list[list[str]], start_row=1, start_col=1):
        """바깥 표 (1,0) 셀 안의 중첩 표 값 채우기 (육상태양광 경사도 구간표)."""
        inner = next(self.cell(outer, 1, 0).iter(HP + "tbl"))
        for i, vals in enumerate(rows):
            for j, v in enumerate(vals):
                self.set_cell(inner, start_row + i, start_col + j, v)
        return inner

    def set_cell_tail(self, tbl, r, c, text):
        """셀 안 중첩 표 뒤의 마지막 직접 문단(캡션) 텍스트만 교체."""
        sub = self.cell(tbl, r, c).find(HP + "subList")
        ps = [p for p in sub.findall(HP + "p") if next(p.iter(HP + "tbl"), None) is None]
        if ps:
            self.set_p_text(ps[-1], text)

    # ------------------------------------------------------------ 글자색
    def charpr_color(self, cid: str, color: str) -> str:
        """글자 모양 cid와 같고 색만 다른 글자 모양 id (없으면 header.xml에 복제해 추가)."""
        base = self._charprs.get(cid)
        if base is None or (base.get("textColor") or BLACK).upper() == color:
            return cid
        key = (cid, color)
        if key not in self._color_cache:
            new = copy.deepcopy(base)
            nid = str(max(int(i) for i in self._charprs) + 1)
            new.set("id", nid)
            new.set("textColor", color)
            base.getparent().append(new)
            self._charprs[nid] = new
            props = base.getparent()
            props.set("itemCnt", str(len(props.findall(HH + "charPr"))))
            self._color_cache[key] = nid
            self.header_changed = True
        return self._color_cache[key]

    def colorize(self, p):
        """프로그램이 채운 문단: 기본 검은색, '확인 필요' 구절만 붉은색 (run 분할)."""
        runs = p.findall(HP + "run")
        if not runs or any(ch.tag != HP + "t" for r in runs for ch in r):
            return                                  # 그림·컨트롤이 든 문단은 건드리지 않음
        text = txt(p)
        base = runs[0].get("charPrIDRef")
        black = self.charpr_color(base, BLACK)
        spans, last = [], 0
        for m in EMPH.finditer(text):
            s = max(text.rfind(d, 0, m.start()) for d in EMPH_DELIMS) + 1
            while s < m.start() and text[s] == " ":
                s += 1
            s = max(s, last)
            spans.append((s, m.end()))
            last = m.end()
        segs, pos = [], 0
        for s, e in spans:
            if s > pos:
                segs.append((text[pos:s], black))
            segs.append((text[s:e], self.charpr_color(base, RED)))
            pos = e
        if pos < len(text) or not segs:
            segs.append((text[pos:], black))
        anchor = runs[0]
        for seg, cid in segs:
            r = etree.Element(HP + "run", charPrIDRef=cid)
            t = etree.SubElement(r, HP + "t")
            t.text = seg
            anchor.addprevious(r)
        for r in runs:
            p.remove(r)

    @staticmethod
    def make_splittable(tbl):
        """'글자처럼 취급' 표를 문단 기준 배치로 바꿔 쪽 경계에서 행 단위로 나뉘게 한다(pageBreak=CELL)."""
        pos = tbl.find(HP + "pos")
        if pos is not None and pos.get("treatAsChar") == "1":
            pos.set("treatAsChar", "0")
            tbl.set("pageBreak", "CELL")
            tbl.set("textWrap", "TOP_AND_BOTTOM")

    def set_page_break(self, key: str, on=True):
        try:
            i = self.find(ANCHORS.get(key, key))
        except KeyError:
            return
        self.kids[i].set("pageBreak", "1" if on else "0")

    # ------------------------------------------------------------ 줄 배치 (build.py)
    @staticmethod
    def _cw(ch, h):
        if ch == " ":
            return 0.32 * h
        if ord(ch) < 128:
            return (0.55 if ch.isalnum() else 0.35) * h
        return 1.0 * h

    def _layout(self, p):
        la = p.find(HP + "linesegarray")
        segs = la.findall(HP + "lineseg") if la is not None else []
        if not segs:
            return None
        f = dict(segs[0].attrib)
        h, width, text = int(f["textheight"]), int(f["horzsize"]), txt(p)
        lines, start, acc = [], 0, 0.0
        for idx, ch in enumerate(text):
            w = self._cw(ch, h)
            if acc + w > width and idx > start:
                lines.append(start)
                start, acc = idx, 0.0
            acc += w
        lines.append(start)
        return la, f, lines

    def _seg_count(self, p):
        la = p.find(HP + "linesegarray")
        return len(la.findall(HP + "lineseg")) if la is not None else 1

    def _line_count(self, p):
        r = self._layout(p)
        return len(r[2]) if r else 1

    def _relayout(self):
        for p in self.modified:
            r = self._layout(p)
            if r is None:
                continue
            la, f, lines = r
            v0 = int(f["vertpos"])
            for sg in list(la):
                la.remove(sg)
            for k, st in enumerate(lines):
                e = etree.SubElement(la, HP + "lineseg")
                for a, v in f.items():
                    e.set(a, v)
                e.set("textpos", str(st))
                e.set("vertpos", str(v0 + k * (int(f["vertsize"]) + int(f["spacing"]))))
        seen = []
        for p in self.modified:
            sl = p.getparent()
            while sl is not None and sl.tag != HP + "subList":
                sl = sl.getparent()
            if sl is None or sl in seen:
                continue
            seen.append(sl)
            cur = 0
            for q in sl.findall(HP + "p"):
                la = q.find(HP + "linesegarray")
                segs = la.findall(HP + "lineseg") if la is not None else []
                if not segs:
                    continue
                v0 = int(segs[0].get("vertpos"))
                delta = max(cur, v0) - v0
                for sg in segs:
                    sg.set("vertpos", str(int(sg.get("vertpos")) + delta))
                last = segs[-1]
                cur = int(last.get("vertpos")) + int(last.get("vertsize")) + int(last.get("spacing"))
            tc = sl.getparent()
            span = tc.find(HP + "cellSpan")
            if span is not None and span.get("rowSpan") != "1":
                continue
            cs = tc.find(HP + "cellSz")
            mar = tc.find(HP + "cellMargin")
            m = (int(mar.get("top")) + int(mar.get("bottom"))) if mar is not None else 282
            want = cur + m + 100
            if want > int(cs.get("height")):
                tr = tc.getparent()
                for c2 in tr.findall(HP + "tc"):
                    s2 = c2.find(HP + "cellSz")
                    s2.set("height", str(max(int(s2.get("height")), want)))
                self._fix_tbl_height(tr.getparent())
        for p, ht in self.pic_paras:
            for ls in p.findall(HP + "linesegarray"):
                p.remove(ls)
            la = etree.SubElement(p, HP + "linesegarray")
            e = etree.SubElement(la, HP + "lineseg")
            for a, v in dict(textpos="0", vertpos="0", vertsize=str(ht), textheight=str(ht),
                             baseline=str(int(ht * 0.85)), spacing="0", horzpos="0", horzsize="44335",
                             flags="393216").items():
                e.set(a, v)

    @staticmethod
    def _fix_tbl_height(tbl):
        tot = sum(max(int(c.find(HP + "cellSz").get("height")) for c in tr.findall(HP + "tc"))
                  for tr in tbl.findall(HP + "tr"))
        tbl.find(HP + "sz").set("height", str(tot))

    # ------------------------------------------------------------ 한 쪽 맞춤 (표지·1쪽·연결 표)
    def _kid_height(self, k) -> int:
        t = next(k.iter(HP + "tbl"), None)
        if t is not None and t.find(HP + "pos") is not None and t.find(HP + "pos").get("treatAsChar") == "1":
            return int(t.find(HP + "sz").get("height")) + 600
        la = k.find(HP + "linesegarray")
        if la is None:
            return 1600
        return sum(int(s.get("vertsize")) + int(s.get("spacing")) for s in la.findall(HP + "lineseg")) + 300

    @staticmethod
    def _is_blank(k) -> bool:
        return not txt(k).strip() and not any(
            e.tag in (HP + "tbl", HP + "pic", HP + "ctrl", HP + "secPr") for e in k.iter())

    @staticmethod
    def _drop_linesegs(kids):
        """본문 문단의 줄 위치 정보를 지워 한글이 다시 배치하게 한다."""
        for k in kids:
            for la in k.findall(HP + "linesegarray"):
                k.remove(la)

    def _kid_index(self, kids, tbl):
        k = next((a for a in tbl.iterancestors() if a.getparent() is self.root), None)
        return None if k is None else kids.index(k)

    @staticmethod
    def _page_bounds(kids, idx):
        """idx 문단이 속한 쪽 묶음의 [시작, 끝) — pageBreak 문단에서 끊는다."""
        a = idx
        while a > 0 and kids[a].get("pageBreak") != "1":
            a -= 1
        b = idx + 1
        while b < len(kids) and kids[b].get("pageBreak") != "1":
            b += 1
        return a, b

    def fit_cover(self, fx):
        """표지는 항상 한 쪽: 제목이 늘어난 만큼 빈 줄을 지워 로고가 넘어가지 않게 한다."""
        if not self.cover_base:
            return
        tbl, base_h, base_need = self.cover_base
        kids = list(self.root)
        end = next((i for i in range(1, len(kids)) if kids[i].get("pageBreak") == "1"), len(kids))
        cover = kids[:end]
        last = cover[-1].findall(f"{HP}linesegarray/{HP}lineseg")
        if not last:
            return
        bottom = int(last[-1].get("vertpos")) + int(last[-1].get("vertsize"))      # 양식의 표지 맨 아래
        growth = max(sum(fx.natural_rows(tbl)) - base_need, 0)
        cells = tbl.findall(f"{HP}tr/{HP}tc")
        if len(cells) == 1:
            cells[0].find(HP + "cellSz").set("height", str(base_h + growth))
            tbl.find(HP + "sz").set("height", str(base_h + growth))
        excess = bottom + growth - (layout.BODY_H - layout.SAFE)
        ti = self._kid_index(kids, tbl)
        di = next((i for i in range(ti + 1, end) if txt(kids[i]).strip()), end)    # 작성년월 문단
        blanks = [i for i in range(end) if self._is_blank(kids[i])]
        # 지우는 순서: 작성년월 아래 → 제목과 작성년월 사이 → 제목 위 (각각 아래쪽부터)
        order = sorted(blanks, key=lambda i: (0 if i > di else 1 if i > ti else 2, -i))
        removed = 0
        for i in order:
            if excess <= 0:
                break
            h = fx.kid_height(kids[i])
            self.root.remove(kids[i])
            excess -= h
            removed += 1
        self._drop_linesegs([k for k in cover if k.getparent() is not None])
        if removed:
            self.fit_log.append(f"표지: 빈 줄 {removed}개 삭제")
        if excess > 0:
            self.warnings.append("표지가 한 쪽을 넘을 수 있음 — 대상지 주소(제목)를 줄여 주세요")

    def fit_summary(self, fx):
        """1쪽(개요·종합분석·입지검토 종합): 표 안 줄간격을 120%까지 낮춰 한 쪽에 넣는다."""
        if not self.summary_tables:
            return
        kids = list(self.root)
        idx = [self._kid_index(kids, t) for t in self.summary_tables]
        first = self._page_bounds(kids, min(idx))[0]
        last = max(idx)
        group = kids[first:last + 1]
        tables = [t for k in group for t in k.findall(f"{HP}run/{HP}tbl")][1:]     # 첫 표 = '개요' 머리 띠
        breaks = [k for k in group[1:] if k.get("pageBreak") == "1"]
        for k in breaks:                          # 양식이 나눠 둔 경우(골프장)도 먼저 한 쪽에 모아 본다
            k.set("pageBreak", "0")
        cap = fx.fit_group(group, tables, SPACING_STEPS)
        if cap is None:                           # 표 사이 빈 줄까지 지우고 다시
            blanks = [k for k in group if self._is_blank(k)]
            cap = fx.fit_group([k for k in group if k not in blanks], tables, SPACING_STEPS)
            if cap is not None:
                for k in blanks:
                    self.root.remove(k)
        if cap is not None:
            self._drop_linesegs([k for k in group if k.getparent() is not None])
            self.fit_log.append(f"1쪽: 한 쪽에 맞춤 (줄간격 {cap[0] or '양식 그대로'})")
            return
        for k in breaks:
            k.set("pageBreak", "1")
        if not breaks:
            self.warnings.append("1쪽(개요·종합분석·입지검토 종합)이 줄간격 120%에서도 한 쪽을 넘음 — 문구를 줄여 주세요")
            return
        self.fit_log.append("1쪽: 양식대로 두 쪽으로 나눔 (한 쪽에는 들어가지 않음)")
        self.fit_targets = tables + self.fit_targets

    def fit_tables(self, fx):
        """연결 표: 줄간격 120% → 장평 85%까지 낮춰 제목과 같은 쪽에 넣는다."""
        done: list = []
        for tbl in self.fit_targets:
            if any(tbl is t for t in done):
                continue
            kids = list(self.root)
            idx = self._kid_index(kids, tbl)
            if idx is None:
                continue
            first = self._page_bounds(kids, idx)[0]
            name = txt(kids[max(idx - 1, 0)]).strip()[:24] or txt(tbl)[:16]
            steps = SPACING_STEPS + RATIO_STEPS
            cap = fx.fit_group(kids[first:idx + 1], [tbl], steps)
            if cap is None:
                # 같은 쪽 앞에 다른 표가 있으면 제목부터 새 쪽에서 다시 맞춘다
                if any(kids[i].find(f"{HP}run/{HP}tbl") is not None for i in range(first, idx)):
                    j = idx
                    while j - 1 > first and kids[j - 1].find(f"{HP}run/{HP}tbl") is None and j > idx - 2:
                        j -= 1
                    kids[j].set("pageBreak", "1")
                    first = j
                    cap = fx.fit_group(kids[first:idx + 1], [tbl], steps)
            done.append(tbl)
            if cap is None:                       # 줄여도 한 쪽보다 큼: 글 모양은 그대로, 행 단위로 이어지게
                fx.apply(tbl, (None, None), fx.natural_rows(tbl))
                self.make_splittable(tbl)
                self.fit_log.append(f"'{name}' 표: 한 쪽보다 길어 다음 쪽으로 이어짐")
            elif cap != (None, None):
                self.fit_log.append(f"'{name}' 표: 줄간격 {cap[0]}%" + (f", 장평 {cap[1]}%" if cap[1] else ""))
            self._drop_linesegs([kids[idx]])

    def fit_titles(self, fx):
        """표지 대상지명과 번호 제목(1. 2. …)은 한 줄에: 넘칠 때만 글자 폭을 좁힌다."""
        if self.cover_base:
            tc = self.cell(self.cover_base[0], 0, 0)
            p = tc.find(HP + "subList").find(HP + "p")
            w = int(tc.find(HP + "cellSz").get("width")) - fx._margins(tc, self.cover_base[0])[0]
            if not fx.one_line(p, w):
                self.warnings.append("표지 대상지명이 길어 두 줄로 나올 수 있음 — ④에서 표지 제목을 줄여 주세요")
        for k in self.root:
            if re.match(r"\s*\d\.\s", txt(k)) and next(k.iter(HP + "tbl"), None) is None:
                fx.one_line(k, layout.TEXT_W, min_size=100)

    def fit_pages(self):
        fx = Fitter(self)
        # _relayout 의 줄 위치는 글자 수로 어림한 값이라 한글이 그대로 쓰면 줄이 일찍 끊긴다. 본문 문단은 여기서 지운다
        self._drop_linesegs([p for p in self.modified if p.getparent() is self.root])
        self.fit_titles(fx)
        self.fit_cover(fx)
        self.fit_summary(fx)
        self.fit_tables(fx)
        self._drop_linesegs(self.modified)                        # 표 안 문단도 한글이 다시 배치하게 한다

    # ------------------------------------------------------------ 저장
    def save(self, out: str | Path, preview_text: str = "", tokens: set | None = None, exclude: str = "") -> dict:
        for p in self.modified:
            self.colorize(p)
        self._relayout()
        self.fit_pages()
        xml = etree.tostring(self.root, xml_declaration=True, encoding="UTF-8", standalone=True).decode("utf8")
        body = txt(self.root)
        residual = sorted(w for w in (tokens or set()) if w in body and w not in exclude)
        if "??" in body:
            residual.append("??")
        refs = set(re.findall(r'binaryItemIDRef="([^"]+)"', xml))
        hpf = self.z.read("Contents/content.hpf").decode("utf8")
        drop = []
        for m in re.finditer(r'<opf:item id="(image\d+)" href="([^"]+)"[^>]*/>', hpf):
            if m.group(1) not in refs:
                drop.append(m.group(2))
                hpf = hpf.replace(m.group(0), "")
        items = "".join(f'<opf:item id="{k}" href="BinData/{k}.jpg" media-type="image/jpg" isEmbeded="1"/>'
                        for k in self.new_images)
        hpf = hpf.replace("</opf:manifest>", items + "</opf:manifest>")
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        check_writable(out)
        tmp = out.with_suffix(".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
            for info in self.z.infolist():
                n = info.filename
                if n in drop or n == "Preview/PrvImage.png":
                    continue
                data = self.z.read(n)
                if n == "Contents/section0.xml":
                    data = xml.encode("utf8")
                elif n == "Contents/content.hpf":
                    data = hpf.encode("utf8")
                elif n == "Contents/header.xml" and self.header_changed:
                    data = etree.tostring(self.header, xml_declaration=True, encoding="UTF-8", standalone=True)
                elif n == "Preview/PrvText.txt":
                    data = preview_text.encode("utf8")
                zi = zipfile.ZipInfo(n, date_time=info.date_time)
                zi.compress_type = zipfile.ZIP_STORED if n == "mimetype" else zipfile.ZIP_DEFLATED
                zo.writestr(zi, data)
            for k, p in self.new_images.items():
                zo.write(p, f"BinData/{k}.jpg")
        try:
            os.replace(tmp, out)
        except PermissionError:                      # 한글에서 같은 파일을 열어 둔 경우
            tmp.unlink(missing_ok=True)
            raise OutputLocked(out) from None
        return {"path": str(out), "size": out.stat().st_size, "residual": residual, "warnings": self.warnings,
                "layout": self.fit_log}


class OutputLocked(PermissionError):
    """내보낼 hwpx 가 다른 프로그램(한글 등)에서 열려 있어 덮어쓸 수 없음."""

    def __init__(self, path):
        self.path = str(path)
        super().__init__(f"'{Path(path).name}' 파일이 한글 등에서 열려 있어 저장할 수 없습니다. "
                         "열려 있는 hwpx 창을 모두 닫은 뒤 다시 [hwpx 생성]을 눌러 주세요.")


def check_writable(out) -> None:
    """같은 이름의 hwpx 가 열려 있으면(쓰기 잠금) 작업 전에 OutputLocked."""
    out = Path(out)
    if out.exists():
        try:
            with open(out, "ab"):
                pass
        except PermissionError:
            raise OutputLocked(out) from None


# ====================================================================== 내용 적용
REVIEW_KEYS = (("환경보전시책", "policy"), ("자연환경", "nature"), ("상수원", "water"), ("기타", "etc"))


def build(template, content: dict, images: dict, out, project_type: str = "golf", redraw_zoning=None) -> dict:
    """content: rules.engine이 만든(그리고 사용자가 편집한) 문구, images: {map_key: jpg}.
    project_type 별 양식(작성예시) 구성은 PROFILES 참조."""
    prof = PROFILES.get(project_type, PROFILES["golf"])
    d = HwpxReport(template)
    tokens = template_tokens(d, prof)
    c = content
    # 표지 (첫 줄 = 대상지, 둘째 줄 '환경입지검토서'는 양식 그대로)
    t = d.title_table()
    ps = d.cell(t, 0, 0).findall(".//" + HP + "p")
    d.cover_base = (t, int(t.find(HP + "sz").get("height")), sum(Fitter(d).natural_rows(t)))
    d.set_p_text(ps[0], c["title"][0])
    di = next(i for i, k in enumerate(d.kids) if re.fullmatch(r"\s*\d{4}\.\s*\d{1,2}\s*", txt(k)))
    d.set_p_text(d.kids[di], c["date"])
    # 개요 (양식에 있는 행만)
    t = d.tbl_containing("위 치")
    d.summary_tables.append(t)
    ov = c["overview"]
    d.set_by_label(t, "위 치", "  " + ov.get("위치", ""))
    if ov.get("규모"):
        d.set_by_label(t, "규 모", ("  ․ " if project_type == "golf" else "  ") + ov["규모"], warn=False)
    if ov.get("용도지역"):
        d.set_by_label(t, "용도지역", "  " + ov["용도지역"], warn=False)
    # 입지검토 종합 O/X 표 (양식에 있는 항목만)
    t = d.summary_ox_table()
    for row in c["summary_table"]:
        hit = next(((r, tc) for r, cc, tc in d.cells(t) if cc == 0 and r > 0 and norm(row["label"]) in norm(txt(tc))),
                   None)
        if hit is None:
            if row.get("optional") is not True:          # 예전 저장본의 NaN 은 표시 없음으로 봄
                d.warnings.append(f"종합표 라벨 없음: {row['label']}")
            continue
        r = hit[0]
        last = max(cc for rr, cc, _ in d.cells(t) if rr == r)
        d.set_cell(t, r, 1, row["ox"])
        d.set_cell(t, r, last, row["text"])
    d.summary_tables.append(t)
    # 종합분석: 골프장 = 단일 열 박스 / 일반사업·육상태양광 = '검토사항 | 검토결과' 표
    if prof["summary"] == "box":
        t, _ = d.tbl_after("summary_box")
        d.set_box(t, c["summary_box"])
        d.summary_tables.append(t)
    else:
        t = d.tbl_containing("검토결과")
        rv = c.get("review") or {}
        for r, cc, tc in d.cells(t):
            if cc != 0 or r == 0:
                continue
            key = next((k for kw, k in REVIEW_KEYS if kw in txt(tc)), None)
            d.set_cell(t, r, 1, rv.get(key) or [" ․ -"])
        d.summary_tables.append(t)
    # 중점검토 ①②③ (양식에 있는 항목만)
    for key in ("check1", "check2", "check3"):
        t, _ = d.tbl_after(key)
        for item in c[key]:
            d.set_by_label(t, item["label"], item["value"], warn=project_type == "golf")
        d.fit_targets.append(t)
    # 사업 유형 전용 표
    if project_type == "golf":
        t, _ = d.tbl_after("golf1")
        for r, slots in c["golf1"].items():
            d.set_slots(t, int(r), 1, slots)
        d.fit_targets.append(t)
        t, _ = d.tbl_after("golf2")
        for r, slots in c["golf2"].items():
            d.set_slots(t, int(r), 1, slots)
        d.fit_targets.append(t)
    if project_type == "solar":
        for key in ("solar_avoid", "solar_careful"):
            t, _ = d.tbl_after(key)
            for item in c[key]:
                d.set_by_label(t, item["label"], item["value"])
            d.fit_targets.append(t)
    # 캡션
    for key, cap in c["captions"].items():
        if key not in prof["maps"]:
            continue
        t, _ = d.tbl_after(*prof["maps"][key])
        if key == "slope" and project_type == "solar":        # 경사도 구간 면적표 + 평균 경사 캡션
            st = c.get("slope_table") or {}
            d.set_nested_table(t, [st.get("area", []), st.get("pct", [])])
            d.set_cell_tail(t, 1, 0, cap)
        else:
            d.set_cell(t, 1, 0, cap)
    # 그림 (양식에 그림 자리가 없으면 다른 지도의 그림 문단을 복제)
    donor_anchor = next(iter(prof["maps"].values()))
    donor = d.pic_para(donor_anchor)
    donor = copy.deepcopy(donor) if donor is not None else None
    keys, starts = list(prof["maps"]), prof.get("page_start", set())
    for i, (key, anchor) in enumerate(prof["maps"].items()):
        jpg = images.get(key)
        solo = key in starts and (i + 1 == len(keys) or keys[i + 1] in starts)
        if jpg and os.path.exists(jpg):
            d.set_image(key, jpg, donor, anchor=anchor, solo=solo)
        else:
            d.warnings.append(f"지도 없음: {key}")
    # 도면 쪽 배치: page_start 도면은 새 쪽, 나머지는 앞 도면과 같은 쪽 (한 쪽 2개)
    for key, (anchor, n) in prof["maps"].items():
        if n == 0:
            d.set_page_break(anchor, key in starts)
            # 제목 앞 빈 문단 제거: 제목과 그림이 갈라지거나, 빈 줄만 넘어가 빈 쪽이 생기는 것 방지
            d.prune_empty_before(anchor)
    d.add_zoning(c.get("zoning") or {"national": ["○ 확인 필요 (분석 필요)"], "other": ["○ 확인 필요"]},
                 images.get("zoning"), donor, redraw_zoning)
    prv = c["title"][0] + "\n환경입지검토서\n" + c["date"] + "\n"
    import json as _json
    return d.save(out, prv, tokens, exclude=_json.dumps(c, ensure_ascii=False))
