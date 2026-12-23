"""쪽 맞춤: 표 높이를 한글 조판 규칙으로 계산해 표지·1쪽·연결 표를 한 쪽 안에 넣는다.

높이 = 줄 수 × 글자 크기 × 줄간격 (마지막 줄의 간격은 제외) + 문단 위·아래 간격 + 셀 안쪽 여백.
넘칠 때 적용 순서
  1) 행의 남는 여백(양식 행 높이)을 줄인다
  2) 표 안 줄간격을 150 → 120%까지 낮춘다
  3) (연결 표만) 글자 장평을 95 → 85%까지 좁힌다
  4) 그래도 넘치면 원래 모양으로 두고 다음 쪽으로 이어지게 한다
글자 크기는 바꾸지 않는다. (예외: 표지 대상지명은 한 줄에 넣기 위해 크기도 줄일 수 있다 — one_line)
"""
from __future__ import annotations

import copy

from lxml import etree

from .. import layout

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HH = "{http://www.hancom.co.kr/hwpml/2011/head}"

MIN_SPACING = 120
MIN_RATIO = 85
# (줄간격 상한 %, 장평 상한 %) — None = 양식 그대로
SPACING_STEPS = [(None, None), (150, None), (140, None), (130, None), (MIN_SPACING, None)]
RATIO_STEPS = [(MIN_SPACING, 90), (MIN_SPACING, MIN_RATIO)]

# 글자 폭 (글자 크기 대비, 장평 100% 기준). 한글 실측 줄 수에 맞춘 값
W_WIDE, W_SPACE, W_DIGIT, W_UPPER, W_LOWER, W_PUNCT = 0.95, 0.40, 0.58, 0.66, 0.52, 0.36


def _char_w(ch: str) -> float:
    if ch == " ":
        return W_SPACE
    if ord(ch) < 128:
        if ch.isdigit():
            return W_DIGIT
        if ch.isupper():
            return W_UPPER
        return W_LOWER if ch.isalpha() else W_PUNCT
    return W_WIDE


class Fitter:
    def __init__(self, report):
        self.r = report
        self.paraprs = {e.get("id"): e for e in report.header.iter(HH + "paraPr")}
        self._pp_cache: dict = {}
        self._cp_cache: dict = {}

    # ------------------------------------------------------------ 글자·문단 모양
    def para_style(self, pid) -> dict:
        s = {"type": "PERCENT", "spacing": 160, "left": 0, "right": 0, "intent": 0, "prev": 0, "next": 0}
        e = self.paraprs.get(pid)
        if e is None:
            return s
        case = e.find(f".//{HP}case")
        b = case if case is not None else e
        ls = b.find(f".//{HH}lineSpacing")
        if ls is not None:
            s["type"], s["spacing"] = ls.get("type"), int(ls.get("value"))
        m = b.find(f".//{HH}margin")
        if m is not None:
            for c in m:
                s[etree.QName(c).localname] = int(c.get("value"))
        return s

    def _clone(self, table: dict, base) -> str:
        new = copy.deepcopy(base)
        nid = str(max(int(i) for i in table) + 1)
        new.set("id", nid)
        props = base.getparent()
        props.append(new)
        table[nid] = new
        props.set("itemCnt", str(len(props)))
        self.r.header_changed = True
        return nid

    def parapr_spacing(self, pid: str, cap: int) -> str:
        """줄간격만 cap%로 낮춘 문단 모양 id."""
        s = self.para_style(pid)
        if s["type"] != "PERCENT" or s["spacing"] <= cap:
            return pid
        key = (pid, cap)
        if key not in self._pp_cache:
            nid = self._clone(self.paraprs, self.paraprs[pid])
            for ls in self.paraprs[nid].iter(HH + "lineSpacing"):    # case·default 양쪽 모두
                if ls.get("type") == "PERCENT":
                    ls.set("value", str(min(int(ls.get("value")), cap)))
            self._pp_cache[key] = nid
        return self._pp_cache[key]

    def charpr_ratio(self, cid: str, cap: int) -> str:
        """장평만 cap%로 좁힌 글자 모양 id."""
        base = self.r._charprs.get(cid)
        ratio = base.find(HH + "ratio") if base is not None else None
        if ratio is None or all(int(v) <= cap for v in ratio.attrib.values()):
            return cid
        key = (cid, cap)
        if key not in self._cp_cache:
            nid = self._clone(self.r._charprs, base)
            rt = self.r._charprs[nid].find(HH + "ratio")
            for k, v in rt.attrib.items():
                rt.set(k, str(min(int(v), cap)))
            self._cp_cache[key] = nid
        return self._cp_cache[key]

    def one_line(self, p, width: int, min_ratio: int = 75, min_track: int = -20, min_size: int = 70) -> bool:
        """문단이 width 안에 한 줄로 들어가게 장평 → 자간 → 글자 크기(양식의 min_size%까지) 순으로 줄인다.
        이미 들어가면 그대로 둔다. 끝내 안 들어가면 False."""
        s = self.para_style(p.get("paraPrIDRef"))
        limit = (width - s["left"] - s["right"] - max(s["intent"], 0)) * 0.97      # 폭 계산 오차 여유
        runs = [(r, r.get("charPrIDRef")) for r in p.findall(HP + "run")]
        steps = [(None, None, 100)] + [(rt, None, 100) for rt in range(95, min_ratio - 1, -5)]
        steps += [(min_ratio, tr, 100) for tr in range(-5, min_track - 1, -5)]
        steps += [(min_ratio, min_track, sz) for sz in range(95, min_size - 1, -5)]
        for ratio, track, size in steps:
            for r, cid in runs:
                r.set("charPrIDRef", self._charpr_narrow(cid, ratio, track, size))
            if sum(w for _, w in self._runs(p, None)[0]) <= limit:
                return True
        return False

    def _charpr_narrow(self, cid: str, ratio, track, size: int) -> str:
        base = self.r._charprs.get(cid)
        if base is None or (ratio is None and track is None and size == 100):
            return cid
        key = (cid, ratio, track, size)
        if key not in self._cp_cache:
            nid = self._clone(self.r._charprs, base)
            new = self.r._charprs[nid]
            new.set("height", str(int(int(base.get("height")) * size / 100)))
            for tag, cap in (("ratio", ratio), ("spacing", track)):
                e = new.find(HH + tag)
                if e is not None and cap is not None:
                    for k, v in e.attrib.items():
                        e.set(k, str(min(int(v), cap)))
            self._cp_cache[key] = nid
        return self._cp_cache[key]

    # ------------------------------------------------------------ 높이 계산
    def _runs(self, p, ratio_cap):
        """([(글자, 폭)], 문단의 글자 크기)."""
        chars, size, empty_size = [], 0, 0
        for run in p.findall(HP + "run"):
            cp = self.r._charprs.get(run.get("charPrIDRef"))
            h = int(cp.get("height")) if cp is not None else 1000
            rt = cp.find(HH + "ratio") if cp is not None else None
            sp = cp.find(HH + "spacing") if cp is not None else None
            ratio = int(rt.get("hangul", 100)) if rt is not None else 100
            if ratio_cap:
                ratio = min(ratio, ratio_cap)
            track = int(sp.get("hangul", 0)) if sp is not None else 0
            text = "".join(t.text or "" for t in run.findall(HP + "t"))
            if text:
                size = max(size, h)
            empty_size = empty_size or h
            chars += [(ch, _char_w(ch) * h * ratio / 100 * (1 + track / 100)) for ch in text]
        return chars, size or empty_size or 1000

    @staticmethod
    def _wrap(chars, first_w, rest_w) -> int:
        lines, acc, limit, last_space = 1, 0.0, first_w, None
        i, start = 0, 0
        while i < len(chars):
            ch, w = chars[i]
            if acc + w > limit and i > start and ch != " ":
                # 어절 단위로 넘기되, 어절이 줄의 절반을 넘으면 글자 단위
                cut = i
                if last_space is not None and sum(c[1] for c in chars[start:last_space + 1]) > limit * 0.5:
                    cut = last_space + 1
                lines, acc, limit, start, last_space = lines + 1, 0.0, rest_w, cut, None
                i = cut
                continue
            if ch == " ":
                last_space = i
            acc += w
            i += 1
        return lines

    def para_metrics(self, p, width: int, cap=(None, None)):
        """(문단 높이, 마지막 줄 아래 간격, 줄 수)."""
        s = self.para_style(p.get("paraPrIDRef"))
        chars, size = self._runs(p, cap[1])
        ls = s["spacing"]
        if s["type"] == "PERCENT":
            if cap[0]:
                ls = min(ls, cap[0])
            gap = int(size * (ls - 100) / 100)
        else:
            gap = int(size * 0.3)
        w = width - s["left"] - s["right"]
        first = w - max(s["intent"], 0)
        rest = w - max(-s["intent"], 0)
        n = self._wrap(chars, max(first, size), max(rest, size))
        return s["prev"] + s["next"] + n * (size + gap), gap, n

    @staticmethod
    def _margins(tc, tbl):
        m = tc.find(HP + "cellMargin") if tc.get("hasMargin") == "1" else tbl.find(HP + "inMargin")
        g = (lambda k: int(m.get(k, 0))) if m is not None else (lambda k: 141)
        return g("left") + g("right"), g("top") + g("bottom")

    def cell_height(self, tc, tbl, cap=(None, None)) -> int:
        mw, mh = self._margins(tc, tbl)
        width = int(tc.find(HP + "cellSz").get("width")) - mw
        total, gap = 0, 0
        for p in tc.find(HP + "subList").findall(HP + "p"):
            inner = p.find(f"{HP}run/{HP}tbl")
            if inner is not None:
                total, gap = total + int(inner.find(HP + "sz").get("height")) + 300, 0
                continue
            h, gap, _ = self.para_metrics(p, width, cap)
            total += h
        return total - gap + mh

    @staticmethod
    def _span(tc) -> int:
        sp = tc.find(HP + "cellSpan")
        return int(sp.get("rowSpan")) if sp is not None else 1

    def natural_rows(self, tbl, cap=(None, None)) -> list[int]:
        trs = tbl.findall(HP + "tr")
        rows = [max([self.cell_height(tc, tbl, cap) for tc in tr.findall(HP + "tc") if self._span(tc) == 1] or [0])
                for tr in trs]
        for i, tr in enumerate(trs):                     # 여러 행에 걸친 셀이 모자라면 마지막 행을 키움
            for tc in tr.findall(HP + "tc"):
                n = self._span(tc)
                if n > 1:
                    short = self.cell_height(tc, tbl, cap) - sum(rows[i:i + n])
                    if short > 0:
                        rows[i + n - 1] += short
        return rows

    def template_rows(self, tbl) -> list[int]:
        """양식의 행 높이 (보기 좋은 여백의 기준)."""
        return [max([int(tc.find(HP + "cellSz").get("height")) for tc in tr.findall(HP + "tc")
                     if self._span(tc) == 1] or [0]) for tr in tbl.findall(HP + "tr")]

    # ------------------------------------------------------------ 적용
    def apply(self, tbl, cap, heights: list[int]):
        """줄간격·장평을 바꾸고 행 높이를 적는다. 셀의 줄 배치 정보는 지워 한글이 다시 계산하게 한다."""
        for p in tbl.iter(HP + "p"):
            if cap[0]:
                p.set("paraPrIDRef", self.parapr_spacing(p.get("paraPrIDRef"), cap[0]))
            if cap[1]:
                for run in p.findall(HP + "run"):
                    run.set("charPrIDRef", self.charpr_ratio(run.get("charPrIDRef"), cap[1]))
        for la in list(tbl.iter(HP + "linesegarray")):
            la.getparent().remove(la)
        for i, tr in enumerate(tbl.findall(HP + "tr")):
            for tc in tr.findall(HP + "tc"):
                tc.find(HP + "cellSz").set("height", str(sum(heights[i:i + self._span(tc)])))
        tbl.find(HP + "sz").set("height", str(sum(heights)))

    # ------------------------------------------------------------ 본문(쪽) 높이
    @staticmethod
    def _outer(tbl) -> int:
        m = tbl.find(HP + "outMargin")
        return (int(m.get("top", 0)) + int(m.get("bottom", 0))) if m is not None else 0

    @staticmethod
    def _anchor_gap(kid) -> int:
        la = kid.find(f"{HP}linesegarray/{HP}lineseg")
        return int(la.get("spacing")) if la is not None else 600

    def kid_height(self, kid) -> int:
        """본문 문단 1개의 높이 (글자처럼 취급 표 문단이면 표 + 바깥 여백)."""
        tbl = kid.find(f"{HP}run/{HP}tbl")
        if tbl is not None and tbl.find(HP + "pos").get("treatAsChar") == "1":
            return int(tbl.find(HP + "sz").get("height")) + self._outer(tbl) + self._anchor_gap(kid)
        segs = kid.findall(f"{HP}linesegarray/{HP}lineseg")
        if segs:
            return sum(int(s.get("vertsize")) + int(s.get("spacing")) for s in segs)
        return self.para_metrics(kid, layout.BOX_W)[0]

    def fit_group(self, kids: list, tables: list, steps: list):
        """kids(한 쪽에 들어가야 하는 본문 문단들)를 한 쪽에 맞춘다.
        성공하면 적용한 (줄간격 상한, 장평 상한), 실패하면 아무것도 바꾸지 않고 None."""
        fixed = 0
        for k in kids:
            t = k.find(f"{HP}run/{HP}tbl")
            if t is not None and any(t is x for x in tables):
                fixed += self._outer(t) + self._anchor_gap(k)
            else:
                fixed += self.kid_height(k)
        room = layout.BODY_H - layout.TABLE_SAFE - fixed
        for cap in steps:
            nat = [self.natural_rows(t, cap) for t in tables]
            need = sum(map(sum, nat))
            if need > room:
                continue
            pref = [[max(a, b) for a, b in zip(n, self.template_rows(t))] for n, t in zip(nat, tables)]
            extra = sum(map(sum, pref)) - need
            alpha = min(1.0, (room - need) / extra) if extra else 0.0
            for t, n, p in zip(tables, nat, pref):
                self.apply(t, cap, [a + int((b - a) * alpha) for a, b in zip(n, p)])
            return cap
        return None
