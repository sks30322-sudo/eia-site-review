"""분석 결과 → 검토서 문구 (규칙 기반). 결과는 화면에서 사용자가 수정한다.

원칙: 자료가 없는 항목은 추정하지 않고 '확인 필요'로 기재한다.
"""
from __future__ import annotations

import datetime as _dt

from ..analysis import ridge as ridge_mod
from . import flow_rules
from .phrases import P

PY_PER_M2 = 0.3025
NEAR = 500          # 보호지역 주변(500m) 기준


# ------------------------------------------------------------------ 표기 도우미
def josa(word: str, pair=("이", "가")) -> str:
    """받침 유무에 따라 조사 선택: josa('○○지맥') → '○○지맥이'."""
    if not word:
        return word
    ch = word.rstrip(")")[-1]
    code = ord(ch) - 0xAC00
    if 0 <= code <= 11171:
        return word + (pair[0] if code % 28 else pair[1])
    return word + pair[0]


# 저수지·호소는 전용 자료가 없어 거리·해당 여부를 판정하지 않는다
RES_VALUE = "확인 필요 (저수지·호소 자료 미확보)"
RES_LINE = "저수지·호소 이격거리·유효저수량 확인 필요 (자료 미확보)"
RUNOFF_NEAR = "검토 필요 (하천 300m 이내)"


def drop_reservoir_claims(analysis: dict, content: dict | None) -> bool:
    """이전 버전 프로젝트 보정: 하천 수면 자료를 저수지로 보고 만든 값·문구만 '확인 필요'로 바꾼다.
    직접 고친 다른 문구는 그대로 둔다. 바꿨으면 True."""
    wat = (analysis or {}).get("water")
    if not isinstance(wat, dict) or wat.get("error") or "reservoir_status" in wat:
        return False
    wat["reservoir"], wat["reservoir_status"] = None, "자료 미확보"
    wat["reservoir_corrected"] = True
    wat["map_stale"] = True                       # 옛 범례('저수지·호소') 수계도는 다시 그려야 함
    if not content:
        return True
    near = any(x and x.get("dist_m", 9e9) <= 300 for x in (wat.get("national"), wat.get("local")))

    def old(v):
        return isinstance(v, str) and ("저수지·호소" in v or "반경 내 저수지 없음" in v or "∘ 저수지 약" in v)

    def fix_lines(lines, new):
        out = []
        for ln in lines:
            ln = new if old(ln) else ln
            if ln != new or new not in out:
                out.append(ln)
        return out

    for item in content.get("check3") or []:
        if old(item.get("value")):
            item["value"] = RES_VALUE
    cells = (content.get("golf1") or {}).get("6")
    if cells and len(cells) > 1 and (old(cells[1]) or cells[1].strip() == "∘ 해당없음"):
        cells[1] = "∘ " + RES_VALUE               # 둘째 칸 = 저수지 300m 기준
    for blk in content.get("summary_box") or []:
        if blk.get("body"):
            blk["body"] = fix_lines(blk["body"], "․ " + RES_LINE)
    review = content.get("review") or {}
    key = "water" if "water" in review else "etc"
    for k in list(review):
        review[k] = fix_lines(review[k], " ․ " + RES_LINE)
    if key in review and not any(RES_LINE in ln for ln in review[key]):
        kept = [ln for ln in review[key] if ln.strip() not in ("․ 해당없음", "․ -")]
        review[key] = kept + [" ․ " + RES_LINE]
    for item in content.get("solar_careful") or []:
        v = item.get("value", "")
        if item.get("label") == "토사유출로 인한 수질" and v in ("해당없음", "검토 필요 (하천·저수지 300m 이내)"):
            item["value"] = RUNOFF_NEAR if near else RES_VALUE
    return True


def lake_dist(m) -> str:
    """저수지·호소 이격거리는 km 근삿값으로 표기 ('약 0.7km 이격')."""
    if m == 0:
        return "대상지 내 위치"
    return f"약 {m / 1000:.1f}km 이격" if m >= 100 else f"약 {max(m, 10) / 1000:.2f}km 이격"


def lake_judge(res):
    """(최근접 저수지 설명, 기준거리 t(m)별 상태 함수). 상태: unknown / near / unnamed / clear."""
    if not res:
        return "", lambda t: "unknown"
    if res.get("dist_m") is None:
        text = f"반경 {res.get('radius_m', 5000) / 1000:.0f}km 내 이름 있는 저수지·호소 없음"
    else:
        text = f"최근접 저수지·호소 {res.get('name') or ''} {lake_dist(res['dist_m'])}".replace("  ", " ")
        if res.get("eff_1000m3"):
            text += f", 유효저수량 {eff_text(res['eff_1000m3'])}"

    def state(t):
        if res.get("dist_m") is not None and res["dist_m"] <= t:
            return "near"
        un = res.get("unnamed_near")
        return "unnamed" if un and un["dist_m"] <= t else "clear"
    return text, state


def _unnamed_text(res) -> str:
    un = res["unnamed_near"]
    return f"이름 없는 수면 {un['area_m2']:,}㎡ {lake_dist(un['dist_m'])}"


def lake_value(res, text, state) -> str:
    """해당 여부 칸 문구."""
    if state == "unknown":
        return RES_VALUE
    if state == "near":
        return f"검토 필요 ({text}{_need_eff(res)})"
    if state == "unnamed":
        return f"확인 필요 ({_unnamed_text(res)}, 저수지 해당 여부)"
    return f"해당없음 ({text})"


def lake_line(res, text, state) -> str:
    """검토결과 본문 한 줄."""
    if state == "unknown":
        return RES_LINE
    if state == "near":
        return text if res.get("eff_1000m3") else f"{text} (유효저수량 확인 필요)"
    return f"{_unnamed_text(res)} (저수지 해당 여부 확인 필요)"


MIN_STORAGE = 300          # 천㎥ = 유효저수량 30만㎥ (상수원·수질 항목, 골프장 중점평가 항목의 기준)


def eff_text(v1000) -> str:
    """천㎥ → '약 9.0만㎥'."""
    return f"약 {v1000 / 10:,.1f}만㎥"


def _need_eff(res) -> str:
    return "" if res.get("eff_1000m3") else ", 유효저수량 확인 필요"


def storage_value(res, text, state, t) -> str:
    """유효저수량 30만㎥ 이상 저수지가 기준인 칸: 기준거리 t(m) 안 저수지의 저수량까지 본다."""
    if state != "near":
        return lake_value(res, text, state)
    inside = [x for x in res.get("near") or [] if x["dist_m"] <= t]
    if not inside:
        return lake_value(res, text, state)
    big = [x for x in inside if (x.get("eff_1000m3") or 0) >= MIN_STORAGE]
    if big:
        x = big[0]
        return f"검토 필요 ({x['name']} {lake_dist(x['dist_m'])}, 유효저수량 {eff_text(x['eff_1000m3'])})"
    if any(not x.get("eff_1000m3") for x in inside):
        return f"검토 필요 ({text.split(', 유효저수량')[0]}, 유효저수량 확인 필요)"
    un = res.get("unnamed_near")
    if un and un["dist_m"] <= t:
        return lake_value(res, text, "unnamed")
    listed = ", ".join(f"{x['name']} {lake_dist(x['dist_m'])}·유효저수량 {eff_text(x['eff_1000m3'])}" for x in inside)
    return f"해당없음 ({listed} — 30만㎥ 미만)"


def runoff_value(river_near: bool, res, text, state) -> str:
    """육상태양광 '토사유출로 인한 수질' (하천·저수지 300m)."""
    if state == "near" or (river_near and state != "unknown"):
        return "검토 필요 (하천·저수지 300m 이내)"
    if river_near:
        return RUNOFF_NEAR
    return "해당없음" if state == "clear" else lake_value(res, text, state)


def km(m) -> str:
    if m is None:
        return "-"
    if m >= 1000:
        return f"약 {m / 1000:.1f}km"
    return f"약 {int(round(m, -1)) if m >= 100 else int(m)}m"


def sep(m) -> str:
    """이격거리 서술: 0이면 '대상지 내 위치'."""
    if m is None:
        return "-"
    return "대상지 내 위치" if m == 0 else f"{km(m)} 이격"


def pct(v) -> str:
    return f"{v:.1f}%"


def dist_phrase(e: dict | None, near_label="이격") -> str:
    """보호지역 결과 dict → '약 11.7km 이격' / '대상지 저촉' / '반경 30km 내 없음'."""
    if not e or e.get("error"):
        return "자료 확인 필요"
    if e.get("inside"):
        return f"대상지 저촉({e.get('name') or e['title']})"
    if e.get("dist_m") is None:
        return f"반경 {e['radius_m'] / 1000:.0f}km 내 없음"
    return f"최근접 {km(e['dist_m'])} {near_label}"


def zone_row(ws: dict | None, zj: dict | None) -> str:
    """종합표 상수원보호구역 칸. 같은 수계 하류의 유하거리만 쓰고 직선거리는 쓰지 않는다."""
    if ws and ws.get("inside"):
        return dist_phrase(ws)
    if zj:
        return zj["text"]
    if not ws or ws.get("error"):
        return "자료 확인 필요"
    return f"반경 {ws['radius_m'] / 1000:.0f}km 내 없음" if ws.get("dist_m") is None else "유하거리 확인 필요"


def heritage_txt(e: dict | None) -> str:
    """V-World 국가유산보호도(LT_C_UO301) 결과 → 문화재보호구역 문구."""
    if not e or e.get("error"):
        return P["heritage_unknown"]
    nm = e.get("name") or "국가유산보호구역"
    if e.get("inside"):
        return f"해당 ({nm} 저촉, 국가유산 현상변경 허가 등 협의 필요)"
    if e.get("dist_m") is None:
        return f"해당없음 (반경 {e['radius_m'] / 1000:.0f}km 내 국가유산보호구역 없음)"
    if e["dist_m"] <= NEAR:
        return f"해당없음 ({nm} {km(e['dist_m'])} 이격, 현장 확인 필요)"
    return f"해당없음 (최근접 {nm} {km(e['dist_m'])} 이격)"


def wetland_txt(w: dict | None, mg: dict | None) -> str:
    """② 습지보호지역·습지주변관리지역 500m 이내 여부."""
    hits = []
    for e in (w, mg):
        if not e or e.get("error"):
            continue
        if e.get("inside"):
            hits.append(f"{e['title']}({e.get('name') or '-'}) 저촉")
        elif _near(e):
            hits.append(f"{e['title']}({e.get('name') or '-'}) {km(e['dist_m'])} 이격")
    if hits:
        return "해당 (" + ", ".join(hits) + ", 관계기관 협의 필요)"
    if failed(w) or failed(mg):
        return "자료 확인 필요"
    return "해당없음"


def _ls_ok(ls):
    return bool(ls) and not ls.get("error") and "grade_pct" in ls


def landslide_avoid(ls) -> str:
    """협의지침 '산사태위험 1,2등급지(산지인 경우)'."""
    if not _ls_ok(ls):
        return "확인 필요 (산사태위험지도 조회 실패)"
    g = ls["grade_pct"]
    if ls["g12_pct"] > 0:
        return f"해당 (1등급 {pct(g['1'])}, 2등급 {pct(g['2'])})"
    return "해당없음"


def landslide_check(ls) -> str:
    """③ '풍수해, 산사태, 지반붕괴 등 재해의 발생 우려'."""
    if not _ls_ok(ls):
        return "추후 검토 필요 (산사태위험지도 확인 필요)"
    if ls["g12_pct"] > 0:
        return f"검토 필요 (산사태위험 1·2등급 {pct(ls['g12_pct'])})"
    return "해당없음 (산사태위험 1·2등급지 없음)"


def landslide_caption(ls) -> str:
    if not _ls_ok(ls):
        return " ‣ 산사태위험지도(산림청) 등급 확인 필요"
    g = ls["grade_pct"]
    parts = ", ".join(f"{k}등급 {pct(v)}" for k, v in g.items() if v > 0) or "위험등급 표시 없음"
    tail = ("대상지 내에 산사태위험지도 1, 2등급지가 위치하는 것으로 조사됨" if ls["g12_pct"] > 0
            else "대상지 내 산사태위험지도 1, 2등급지는 없는 것으로 조사됨")
    return f" ‣ 대상지 : {parts} — {tail}"


def failed(d: dict | None) -> bool:
    """분석을 하지 않았거나 조회에 실패한 결과. 이때는 '해당없음'으로 쓰지 않는다."""
    return not d or bool(d.get("error"))


PROTECT_NAMES = {"wetland": "습지보호지역", "wetland_sido": "습지보호지역", "wetland_mgmt": "습지주변관리지역",
                 "water_source": "상수원보호구역", "wildlife": "야생생물보호구역", "wildlife_sp": "야생생물특별보호구역",
                 "baekdu": "백두대간보호지역", "heritage": "국가유산보호구역", "eco_landscape": "생태경관보전지역",
                 "migratory": "철새도래지", "census": "겨울철 조류 동시센서스", "inland_wetland": "내륙습지",
                 "forest_protect": "산림보호구역"}


def with_gap(value: str, hit: bool, pro: dict, keys) -> str:
    """여러 보호지역을 함께 보는 칸: 일부 자료가 없으면 '해당없음' 대신 '확인 필요', 해당이 있으면 뒤에 덧붙인다."""
    miss = list(dict.fromkeys(PROTECT_NAMES.get(k, k) for k in keys if failed(pro.get(k))))
    if not miss:
        return value
    if hit:
        return f"{value}, {'·'.join(miss)} 자료 확인 필요"
    return f"확인 필요 ({'·'.join(miss)} 자료 조회 실패)"


def _ox(flag: bool, ok: bool = True) -> str:
    """O/X. 자료가 없어(ok=False) 판정할 수 없으면 '-'."""
    if not flag and not ok:
        return "-"
    return "O" if flag else "X"


def _near(e, m=NEAR) -> bool:
    return bool(e) and e.get("dist_m") is not None and e["dist_m"] <= m


# ------------------------------------------------------------------ 메인
def zoning_content(lu: dict | None) -> dict:
    """'1. 용도지역 현황' 표 문구. 국계법 / 다른 법령 각각 한 줄 = 한 항목."""
    if not lu or lu.get("error") or not (lu.get("national") or lu.get("other")):
        why = "조회 실패" if lu and lu.get("error") else "분석 필요"
        return {"national": [f"○ 확인 필요 (용도지역·지역지구 {why})"], "other": ["○ 확인 필요"]}
    nat = [f"○ {n}" for n in lu.get("national") or []] or ["○ 해당없음"]
    oth = [f"○ {o['name']}" + (f"<{o['law']}>" if o.get("law") else "") for o in lu.get("other") or []] or ["○ 해당없음"]
    return {"national": nat, "other": oth}


def zoning_sentence(lu: dict | None) -> str:
    """종합분석용 한 줄: 「국계법」상 용도지역과 다른 법령의 지역지구 요약. 자료가 없으면 빈 문자열."""
    if not lu or lu.get("error"):
        return ""
    zones = [n for n in lu.get("national") or [] if n.endswith("지역") and n != "도시지역"]
    others = [o["name"] for o in lu.get("other") or []]
    if not zones and not others:
        return ""
    txt = f"「국계법」상 용도지역은 {', '.join(zones)}" if zones else "「국계법」상 용도지역 확인 필요"
    if others:
        txt += f"이며, {', '.join(others[:2])}" + \
               (f" 등 {len(others)}건" if len(others) > 2 else "") + "의 다른 법령상 지역지구가 지정되어 있음"
    return txt


def make_content(info: dict, a: dict, manual: dict | None = None) -> dict:
    """info: {address, area_m2, zoning, date, project_type}, a: analysis dict, manual: 수동 입력값."""
    m = manual or {}
    eco = a.get("eco") or {}
    rid = a.get("ridge") or {}
    bas = a.get("basin") or {}
    pro = a.get("protect") or {}
    wat = a.get("water") or {}
    fr = a.get("forest") or {}
    sl = a.get("slope") or {}

    addr = info.get("address", "").strip()
    area = float(info.get("area_m2") or 0)
    date = info.get("date") or _dt.date.today().strftime("%Y. %m").replace(". 0", ". ")
    zoning = info.get("zoning") or "확인 필요"

    e1, e2, e3 = eco.get("grade1_pct", 0) or 0, eco.get("grade2_pct", 0) or 0, eco.get("grade3_incl_pct", 0) or 0
    eco_ok = not eco.get("error") and eco.get("grade2_pct") is not None
    ridge_ok, basin_ok = not failed(rid), not failed(bas)
    river_ok = not failed(wat) and not any("하천망" in x for x in wat.get("errors") or [])
    rid = ridge_mod.normalize(rid)
    cross = rid.get("crossing") or []
    near_r = rid.get("nearest") or {}
    main = bas.get("main")
    special_in = bas.get("special_in") or []
    g20, g25 = sl.get("ge20"), sl.get("ge25")
    ws = pro.get("water_source")
    intake_m = m.get("intake_dist_m")
    intake_name = m.get("intake_name") or "취수장"
    # 하류 유하거리 판정 (하천중심선). None 이면 기존 직선거리 방식
    zj = flow_rules.judge_zone(a.get("flow"), ws)
    ij = flow_rules.judge_intake(a.get("flow"), m.get("intake_location"), intake_name)
    # 직접 입력한 위치·거리가 없을 때만 재난안전데이터 취·정수장 후보를 쓴다
    auto = None if ij or intake_m is not None or (m.get("intake_location") or "").strip() \
        else flow_rules.judge_auto(a.get("flow"))
    ij = ij or auto
    if auto:
        intake_m_shown = None
    elif ij and intake_m is None:
        intake_m_shown = ij.get("straight_m")
    else:
        intake_m_shown = intake_m

    # ---------------------------------------------------- 공통 문장
    eco_txt = f"2등급 {pct(e2)}, 3등급(등급 미부여지 포함) {pct(e3)}"
    if e1 > 0:
        eco_txt = f"1등급 {pct(e1)}, " + eco_txt
    e9 = eco.get("special_pct") or 0
    if e9 > 0:
        eco_txt += f", 별도관리지역 {pct(e9)}"
    eco_need = "확인 필요 (생태자연도 자료 조회 실패)"
    if not eco_ok:
        eco_txt = "확인 필요 (자료 조회 실패)"
    if cross:
        c0 = cross[0]
        ridge_txt = f"{josa(c0['name'])} 대상지를 통과(약 {c0['cross_m']:,}m)"
    else:
        nn = min((v for v in near_r.values() if v), key=lambda v: v["dist_m"], default=None)
        ridge_txt = f"{nn['name']}({nn['cls']}) {sep(nn['dist_m'])}" if nn else "반경 내 산줄기 없음"
    ridge_need = "확인 필요 (산줄기 자료 조회 실패)"
    if not ridge_ok:
        ridge_txt = ridge_need
    ridge_from = f"대상지로부터 {ridge_txt}" if ridge_ok and any(near_r.values()) else ridge_txt     # 통과하지 않을 때
    others = [v for k, v in near_r.items() if v and v["dist_m"] > 0 and k != "지맥"]
    ridge_other = ", ".join(f"{v['name']}({v['cls']}) {sep(v['dist_m'])}" for v in others)

    ref_only = sl.get("reference_only", True)
    slope_ref = "SRTM 30m DEM 기준 참고값" if ref_only else f"{sl.get('dem', '정밀 DEM')} 기준"
    rivers = [x for x in (wat.get("national"), wat.get("local")) if x]
    river_near = min(rivers, key=lambda x: x["dist_m"], default=None)
    small = wat.get("small")
    # 저수지·호소는 수치지형도(N3A_E0052114)로 구한 값만 사용한다
    res = wat.get("reservoir") if wat.get("reservoir_status") == "수치지형도" else None
    lake, lake_state = lake_judge(res)

    # ---------------------------------------------------- 종합분석 박스
    box = [{"head": P["box_nature_head"],
            "body": [f"․ 생태자연도 {eco_txt}, 현존식생 및 식생보전등급은 추후 정밀 조사 필요",
                     f"  - 경사도 20도 이상 지역({pct(g20) if g20 is not None else '확인 필요'}{', 참고값' if ref_only else ''})은 "
                     "식생보전등급 3등급 이상 지역과 중첩 분석하여 보전방안 강구 필요"]}]
    if e9 > 0:
        box.append({"head": "○ 생태자연도 별도관리지역 저촉 여부",
                    "body": [f"․ 대상지의 {pct(e9)}가 생태자연도 별도관리지역(자연공원 등 다른 법률에 따른 보전지역)에 해당",
                             "  - 관계 법률에 따른 행위제한 확인 및 관계기관 협의, 원형보전 검토 필요"]})
    if g25 is not None:
        box.append({"head": P["box_slope25_head"],
                    "body": [f"․ 대상지 : 25° 이상인 지역 {pct(g25)} ({slope_ref})",
                             "  - 충분한 환경보호대책 수립 필요" if g25 >= 40 else
                             ("  - 40% 미만이나 정밀 DEM(10m×10m) 분석으로 확인 필요" if ref_only
                              else "  - 40% 미만으로 해당없음")]})
    if cross:
        box.append({"head": P["box_ridge_head"],
                    "body": [f"․ {ridge_txt}함", "  - 능선축 및 산줄기 보전방안 검토 필요"]})
    elif not ridge_ok:
        box.append({"head": P["box_ridge_head"], "body": [f"․ {ridge_need}"]})
    hits = [v for v in pro.values() if isinstance(v, dict) and (v.get("inside") or _near(v))]
    pro_miss = [v.get("title") or k for k, v in pro.items() if isinstance(v, dict) and v.get("error")]
    if failed(pro):
        pro_miss = ["보호지역 전체"]
    miss_line = f"보호지역 자료 확인 필요 (조회 실패: {', '.join(pro_miss)})" if pro_miss else ""
    if hits or miss_line:
        box.append({"head": "○ 보호지역 저촉 및 인접(500m 이내) 여부",
                    "body": [f"․ {v['title']}({v.get('name') or '-'}) {'저촉' if v.get('inside') else sep(v['dist_m'])}"
                             for v in hits] + (["  - 관계기관 협의 및 보전방안 검토 필요"] if hits else [])
                    + ([f"․ {miss_line}"] if miss_line else [])})
    wnear = [x for x in rivers if x["dist_m"] <= 300]
    river_need = "확인 필요 (하천망 자료 조회 실패)"
    river_line = "하천 이격거리 " + river_need
    if wnear or not river_ok or lake_state(300) in ("near", "unnamed"):
        body = [f"․ {x['name']}({x['cat']}) {sep(x['dist_m'])}" for x in wnear]
        if not river_ok:
            body.append("․ " + river_line)
        if lake_state(300) != "clear":
            body.append("․ " + lake_line(res, lake, lake_state(300)))
        box.append({"head": "○ 하천·호소 수변지역(300m 이내) 여부", "body": body + ["  - 유출수 처리대책 등 수질보전방안 수립 필요"]})
    zone_hit = bool(zj) and zj["status"] != "clear"       # 직선거리만으로는 문구를 만들지 않음
    if auto:
        intake_hit = auto["status"] == "review"       # 후보가 기준 이내일 때만 요약 상자에 올림
    else:
        intake_hit = ij["status"] != "clear" if ij else (intake_m is not None and intake_m <= 15000)
    if zone_hit or special_in or intake_hit:
        body = []
        if zone_hit:
            body.append("․ " + (zj["line"] if zj else f"상수원보호구역({ws.get('name')}) 유하거리 확인 필요"))
        if intake_hit:
            body.append("․ " + (ij["line"] if ij else f"{intake_name} 직선거리 {km(intake_m)}"))
        if special_in:
            body.append(f"․ {special_in[0]['label']} 내 위치")
        tail = "  - 유하거리 자동 산정 경로 확인 필요" if (zj or ij) else "  - 상·하류 유하거리 확인 필요"
        box.append({"head": "○ 골프장 입지기준(상수원·취수장 유하거리) 해당 여부", "body": body + [tail]})

    # ---------------------------------------------------- 입지검토 종합표
    def prow(label, keys, ox_flag=None):
        es = [pro.get(k) for k in keys if pro.get(k)]
        inside = any(e.get("inside") for e in es)
        ok = bool(es) and not any(e.get("error") for e in es)
        cand = [e for e in es if e.get("dist_m") is not None]
        best = min(cand, key=lambda e: e["dist_m"]) if cand else (es[0] if es else None)
        text = dist_phrase(best)
        if not ok and "확인 필요" not in text:
            text += ", 일부 자료 확인 필요"
        return {"label": label, "ox": _ox(inside if ox_flag is None else ox_flag, ok), "text": text}

    baekdu_bad = failed(pro.get("baekdu"))

    summary = [
        {"label": "생태자연도 1등급", "ox": _ox(e1 > 0, eco_ok), "text": eco_txt},
        {"label": "백두대간 보호지역, 정맥, 지맥",
         "ox": _ox(bool(cross) or bool((pro.get("baekdu") or {}).get("inside")), ridge_ok and not baekdu_bad),
         "text": ridge_txt + (", 백두대간보호지역 자료 확인 필요" if ridge_ok and baekdu_bad else "")},
        prow("습지보호지역", ["wetland", "wetland_sido"]),
        prow("야생생물보호구역", ["wildlife", "wildlife_sp"]),
        {"label": "특정도서지역", "ox": "X", "text": "-"},
        {"label": "수질오염총량", "ox": _ox(bool(main), basin_ok),          # '관리지역'·'단위유역' 양식 모두
         "text": f"{main['name']} ({main['label']})" if main else "확인 필요"},
        {"label": "팔당·대청호 상수원", "ox": _ox(bool(special_in), basin_ok),
         "text": special_in[0]["label"] if special_in else "-" if basin_ok else "확인 필요"},
        dict(prow("산림유전자원보호구역", ["forest_gene"]), optional=True),
        dict(prow("겨울철조류동시센서스", ["census"]), optional=True),     # 육상태양광 양식
        dict(prow("겨울철새도래지", ["migratory"]), optional=True),
        {"label": "상수원보호구역", "ox": _ox(bool(ws and ws.get("inside")), not failed(ws)), "text": zone_row(ws, zj)},
        {"label": "취수장", "ox": ("X" if auto["status"] == "clear" else "-") if auto
         else "X" if intake_m_shown is None else _ox(intake_m_shown == 0),
         "text": auto["row"] if auto else
                 P["intake_unknown"] if intake_m_shown is None else f"최근접 {sep(intake_m_shown)}({intake_name})"
                 + (f", 유하거리 {km(ij['flow_m'])}" if ij and ij.get("flow_m") is not None else "")},
    ]

    # ---------------------------------------------------- ① 환경보전시책 지역
    def yn(e, near=0):
        if failed(e):
            return "자료 확인 필요"
        if e.get("inside"):
            return f"해당 ({e.get('name') or e['title']} 저촉)"
        if near and _near(e, near):
            return f"해당없음 ({e.get('name')} {sep(e['dist_m'])}, 검토 필요)"
        return "해당없음"

    check1 = [
        {"label": "대기보전특별대책지역", "value": "해당없음"},
        {"label": "대기환경규제지역", "value": "해당없음"},
        {"label": "수질보전특별대책지역",
         "value": f"해당 ({special_in[0]['label']})" if special_in else
         "해당없음" if basin_ok else "확인 필요 (특별대책지역 자료 조회 실패)"},
        {"label": "자연공원(국립공원", "value": yn(pro.get("park"))},
        {"label": "생태경관보전지역", "value": yn(pro.get("eco_landscape"))},
        {"label": "습지보호지역", "value": yn(pro.get("wetland"))},
        {"label": "야생생물특별보호구역", "value": yn(pro.get("wildlife_sp"))},
        {"label": "백두대간보호지역, 정맥",
         "value": (ridge_txt + ("하며, " + ridge_other if ridge_other else "")) if cross
         else ridge_from},
        {"label": "상수원보호구역", "value": yn(ws)},
        {"label": "수변구역", "value": yn(pro.get("riparian"))},
        {"label": "문화재보호구역", "value": m.get("heritage") or heritage_txt(pro.get("heritage"))},
        {"label": "특정도서", "value": "해당없음"},
        {"label": "환경보전해역", "value": "해당없음"},
        {"label": "특별관리해역", "value": "해당없음"},
        {"label": "악취관리지역", "value": "해당없음"},
    ]

    # ---------------------------------------------------- ② 자연생태계
    age = fr.get("age") or {}
    age_txt = "·".join(f"{k} {pct(v)}" for k, v in list(age.items())[:2] if "영급" in k)
    surveys = [pro.get(k) for k in ("census", "migratory", "inland_wetland")]
    surveys = [s for s in surveys if s and s.get("dist_m") is not None]
    surveys.sort(key=lambda s: s["dist_m"])
    if surveys:
        s0 = surveys[0]
        sv = (f"{s0['title']}({s0['name']}) {sep(s0['dist_m'])}"
              + (", 추후 정밀조사 필요" if s0["dist_m"] <= NEAR else ""))
        sv = ("해당없음 (" + sv + ")") if s0["dist_m"] > NEAR else sv
    else:
        sv = "해당없음"
    sv = with_gap(sv, bool(surveys) and surveys[0]["dist_m"] <= NEAR, pro, ("census", "migratory", "inland_wetland"))
    check2 = [
        {"label": "생태자연도 Ⅰ등급", "value": f"1등급 {pct(e1)} 포함, 원형보전 검토 필요" if e1 > 0 else "해당없음" if eco_ok else eco_need},
        {"label": "생태자연도 Ⅱ등급이면서",
         "value": f"2등급 지역 {pct(e2)} (현장조사 필요)" if e2 > 0 else "해당없음" if eco_ok else eco_need},
        {"label": "식생보전등급 2등급 이상",
         "value": "추후 정밀검토 및 현장조사 필요 ⇒ 경사도 20°이상 "
                  + (f"{pct(g20)}" + ("(참고값)" if ref_only else "") if g20 is not None else "확인 필요")
                  + (f", 임상도 {age_txt}" if age_txt else "")},
        {"label": "습지주변관리지역", "value": wetland_txt(pro.get("wetland"), pro.get("wetland_mgmt"))},
        {"label": "생태경관보전지역(예정지 포함)", "value": yn(pro.get("eco_landscape"), NEAR)},
        {"label": "자연공원의 경계선", "value": yn(pro.get("park"), NEAR)},
        {"label": "야생동식물보호구역", "value": yn(pro.get("wildlife"), NEAR)},
        {"label": "생태계변화 관찰지역", "value": sv},
        {"label": "해안지역의 자연경관", "value": "해당없음"},
        {"label": "기암괴석", "value": "추후 현장조사 필요"},
        {"label": "멸종위기야생동식물 서식지", "value": "추후 정밀조사 및 검토 필요"},
        {"label": "5~6부 능선",
         "value": f"{cross[0]['name']}(능선축) 통과, 추후 검토 필요" if cross else "별도 검토 필요"},
    ]

    # ---------------------------------------------------- ③ 상수원·하천
    if zj:
        ws_txt = zj["text"]
    elif ws and not ws.get("error") and ws.get("dist_m") is None:
        ws_txt = f"해당없음 (반경 {ws['radius_m'] / 1000:.0f}km 내 상수원보호구역 없음)"
    else:
        ws_txt = "확인 필요 (하천중심선 유하거리 미산정)"
    if ij:
        in_txt = ij["text"]
    elif intake_m is None:
        in_txt = P["intake_unknown"]
    elif intake_m <= 15000:
        in_txt = f"검토 필요 ({intake_name} 직선거리 {km(intake_m)}, 유하거리 확인 필요)"
    else:
        in_txt = f"해당없음 ({intake_name} {sep(intake_m)})"
    riv_txt = (f"해당없음 (최근접 {river_near['name']}({river_near['cat']}) {sep(river_near['dist_m'])})"
               if river_near and river_near["dist_m"] > 100 else
               (f"해당 ({river_near['name']} {km(river_near['dist_m'])})" if river_near else "해당없음" if river_ok else river_need))
    check3 = [
        {"label": "이용시 발생 하․폐수", "value": "추후 검토 필요"},
        {"label": "상수원보호구역이 지정·공고된 경우에는", "value": ws_txt},
        {"label": "지정·공고되지 아니한 경우", "value": in_txt},
        {"label": "지하수법", "value": "추후 검토 필요"},
        {"label": "공장 또는 산업단지의 경우", "value": "해당없음"},
        {"label": "공장 또는 산업단지 이외의 시설인 경우", "value": storage_value(res, lake, lake_state(200), 200)},
        {"label": "하천법에 의한 국가하천", "value": riv_txt},
    ]

    # ---------------------------------------------------- 골프장 표 (중점평가 규정 / 입지기준)
    golf1 = {
        "2": ["∘ 충분한 환경보호대책 수립 필요" if (g25 or 0) >= 40 else
              "∘ 확인 필요 (경사도 미산정)" if g25 is None else "∘ 해당없음(40% 미만)",
              f"∘ 대상지 : 25° 이상인 지역 {pct(g25) if g25 is not None else '확인 필요'}" + ("(참고값)" if ref_only else "")],
        "4": [f"∘ 2등급 {pct(e2)}, 현지조사 후 확인될 시 원형보전 검토 필요" if (e1 + e2) > 0 else
              "∘ 해당없음" if eco_ok else f"∘ {eco_need}",
              f"∘ 1등급 {pct(e1)}, 제척 또는 원형보전 검토 필요" if e1 > 0 else "∘ 해당없음" if eco_ok else f"∘ {eco_need}",
              "∘ 현지조사 후 확인될 시 저감방안 강구 필요"],
        "6": ["∘ 추후 검토 필요" if wnear else "∘ 해당없음" if river_ok else f"∘ {river_need}",
              "∘ " + storage_value(res, lake, lake_state(300), 300),
              ("∘ 해당(" + ", ".join(f"{x['name']} {km(x['dist_m'])}" for x in wnear) + ")") if wnear else
              "∘ 해당없음" if river_ok else f"∘ {river_need}",
              "∘ 해당" if _near(pro.get("riparian"), 300) or (pro.get("riparian") or {}).get("inside") else
              "∘ 확인 필요 (수변구역 자료 조회 실패)" if failed(pro.get("riparian")) else "∘ 해당없음"],
        "8": [f"∘ {cross[0]['name']} 통과, 산줄기 보전방안 검토 필요" if cross else
              "∘ 해당없음" if ridge_ok else f"∘ {ridge_need}"],
    }
    states = [zj["status"] if zj else ("unknown" if ws and not ws.get("error") and ws.get("dist_m") is not None
                                       else "unknown" if failed(ws) else None),
              ij["status"] if ij else ("review" if intake_m is not None and intake_m <= 15000 else None)]
    if "review" in states or special_in:
        rule1_txt = "∘ 검토 필요(유하거리 확인)"
    elif "unknown" in states or not basin_ok:
        rule1_txt = "∘ 확인 필요(유하거리)"
    elif ij or intake_m is not None:
        rule1_txt = "∘ 해당없음"
    else:
        rule1_txt = "∘ 해당없음(취수장 확인 필요)"
    golf2 = {"1": [rule1_txt,
                   "∘ 해당없음",
                   "∘ 확인 필요" if special_in or not basin_ok else "∘ 해당없음"]}

    # ---------------------------------------------------- 캡션
    ftype = fr.get("type") or {}
    spec = [(k, v) for k, v in (fr.get("species") or {}).items() if k not in ("무립목지/비산림", "제지")][:3]
    unc = fr.get("uncovered_pct")
    dia = fr.get("diameter") or {}
    dia_top = next(((k, v) for k, v in dia.items() if "경목" in k), None)
    cap = {
        "eco": f" ‣ 대상지 : 생태자연도 {eco_txt.replace('2등급', '2등급 권역', 1)}",
        "forest_type": (" ‣ 대상지 : " + ", ".join(f"{k} {pct(v)}" for k, v in ftype.items() if k != "무립목지/비산림")
                        + (f" (주요 수종 : {', '.join(f'{k} {pct(v)}' for k, v in spec)})" if spec else "")
                        + (f" ※ 임상도 미구분지 {pct(unc)}" if unc else "")) if ftype else " ‣ 임상도 확인 필요",
        "forest_age": (" ‣ 대상지 : " + ", ".join(f"{k} {pct(v)}" for k, v in age.items() if "영급" in k)
                       + (f" ({dia_top[0]} {pct(dia_top[1])})" if dia_top else "")
                       + (f" ※ 임상도 미구분지 {pct(unc)}" if unc else "")) if age else " ‣ 임상도 확인 필요",
        "ridge": (f" ‣ {josa(cross[0]['name'])} 대상지를 약 {cross[0]['cross_m']:,}m 통과"
                  + (f"하며, {ridge_other}되어 있음" if ridge_other else "함")) if cross
        else " ‣ " + ridge_from + ("되어 있음" if ridge_from.endswith("이격") else ""),
        "slope": (f" ‣ 대상지 : 경사도 20도 이상 {pct(g20)}, 25도 이상 {pct(g25)} 분포(평균 경사도 {sl.get('mean')}도)"
                  + (f" ※ {slope_ref}으로 정밀 DEM 분석 필요" if ref_only else f" ※ {slope_ref}")) if g20 is not None else " ‣ 경사도 확인 필요",
        "basin": (f" ‣ 대상지는 수질오염총량 단위유역 중 “{main['name']}”단위유역({main['label']})에 위치함"
                  if main else " ‣ 수질오염총량 단위유역 확인 필요"),
        "water": " ‣ 대상지 인근 수계 : " + ", ".join(
            ([f"{river_near['cat']} {river_near['name']} {sep(river_near['dist_m'])}"] if river_near else [] if river_ok else ["국가·지방하천 확인 필요"])
            + ([("소하천구역" if small['name'] in ("(무명)", "") else f"소하천({small['name']})")
                 + f" {sep(small['dist_m'])}"] if small else []))
                 + " ※ 방류(우수 유입) 하천은 사업계획 수립 후 확정 필요",
    }

    ptype = info.get("project_type") or "golf"
    loc = f"{addr}번지 일원" if addr and addr[-1].isdigit() else f"{addr} 일원"
    out = {
        "project_type": ptype,
        "title": [f"{addr} 일원" + ("(골프장)" if ptype == "golf" else "")],
        "date": date,
        "summary_table": summary,
        "check1": check1,
        "check2": check2,
        "check3": check3 + ([{"label": "재해의 발생 우려", "value": landslide_check(a.get("landslide"))}]
                            if ptype == "solar" else []),
        "captions": cap,
        "zoning": zoning_content(a.get("landuse")),
    }
    if ptype == "golf":
        out.update({
            "overview": {"위치": loc, "규모": (f"총 {area:,.0f}㎡ (약 {area * PY_PER_M2:,.0f}평) / 용도지역 : {zoning}"
                                             if area else "확인 필요")},
            "summary_box": box, "golf1": golf1, "golf2": golf2,
        })
        return out

    # ---------------------------------------------------- 일반사업·육상태양광 공통: 검토사항 | 검토결과
    out["overview"] = {"위치": loc, "규모": f"{area:,.0f}㎡" if area else "확인 필요", "용도지역": zoning}
    fpro = pro.get("forest_protect") or {}
    policy_hits = [v for k, v in pro.items() if isinstance(v, dict) and v.get("inside")
                   and k not in ("census", "migratory", "inland_wetland", "heritage", "forest_protect")]
    policy = [f" ․ 대상지 내에 {v['title']}({v.get('name') or '-'})이(가) 위치함" for v in policy_hits]
    if special_in:
        policy.append(f" ․ {special_in[0]['label']} 내 위치")
    elif not basin_ok:
        policy.append(" ․ 수질보전특별대책지역 확인 필요 (자료 조회 실패)")
    if miss_line:
        policy.append(f" ․ {miss_line}")
    zs = zoning_sentence(a.get("landuse"))
    if zs:
        policy.insert(0, f" ․ {zs}")
    if ptype == "solar":
        policy.insert(0, f" ․ 본 사업대상지는 총 {area:,.0f}㎡이며, 용도지역은 {zoning}임")
        if fpro.get("inside"):
            policy.append(f" ․ 대상지 내에 산림보호구역({fpro.get('name') or '-'})이 위치함")
    nature = [f" ․ 생태자연도 {eco_txt}{'이며' if eco_ok else ''}, 현존식생 및 식생보전등급 현황은 추후 정밀 조사 필요"]
    if e9 > 0:
        nature.append(f"  ⇒ 별도관리지역 {pct(e9)} 포함으로 관계 법률(자연공원법 등)에 따른 행위제한 확인 및 "
                      "관계기관 협의, 원형보전 검토 필요")
    if g20 is not None:
        nature.append(f"  ⇒ 급경사지(20도 이상) {pct(g20)}{'(참고값)' if ref_only else ''}로 "
                      "식생보전 3등급 중첩 지역 및 능선축 보전방안 검토 필요")
    nature.append(" ․ 우수경관(지형, 지질 등) 및 멸종위기야생동식물 부분은 환경영향평가시 해당 분야 상세 조사시 정밀 재조사 필요")
    water = []
    if zj:
        if zj["status"] != "clear":
            water.append(" ․ " + zj["line"])
    if ij and ij["status"] != "clear":
        water.append(" ․ " + ij["line"])
    for x in wnear:
        water.append(f" ․ {x['name']}({x['cat']}) {sep(x['dist_m'])}")
    if not river_ok:
        water.append(f" ․ {river_line}")
    if lake_state(300) != "clear":
        water.append(" ․ " + lake_line(res, lake, lake_state(300)))
    etc = []
    old = round(sum(v for k, v in age.items() if k.endswith("영급") and k[:-2].isdigit() and int(k[:-2]) >= 5), 1)
    if old > 0:
        etc += [" ․ 대상지의 임상도 조사결과 검토 필요", f"  ⇒ 임상도 5영급 이상이 {pct(old)}"]
    if cross:
        etc.append(f" ․ {cross[0]['name']}(능선축) 통과 — 산줄기 보전방안 검토 필요")
    elif not ridge_ok:
        etc.append(f" ․ 산줄기 {ridge_need}")

    # ---------------------------------------------------- 육상태양광: 협의지침 회피·신중검토
    if ptype == "solar":
        prot_keys = ("eco_landscape", "wildlife", "wildlife_sp", "wetland", "water_source")
        legal_in = [pro[k] for k in prot_keys if (pro.get(k) or {}).get("inside")]
        if fpro.get("inside"):
            legal_in.append(fpro)
        ridge_near = [e for e in (rid.get("items") or [])
                      if e["dist_m"] <= ridge_mod.buffer_m(e["cls"])]
        baek = pro.get("baekdu") or {}
        if baek.get("inside"):
            r1 = f"해당 (백두대간보호지역 {baek.get('name') or ''} 저촉)"
        elif ridge_near:
            r1 = "해당 (" + ", ".join(
                f"{e['name']} 대상지 통과(약 {e['cross_m']:,}m)" if e["dist_m"] == 0 and e.get("cross_m")
                else f"{e['name']} {sep(e['dist_m'])}" for e in ridge_near) + ")"
        else:
            nn = min((v for v in near_r.values() if v), key=lambda v: v["dist_m"], default=None)
            r1 = f"{nn['name']} {sep(nn['dist_m'])}" if nn else "해당없음"
            if not ridge_ok:
                r1 = ridge_need
            elif baekdu_bad:
                r1 = f"{r1}, 백두대간보호지역 자료 확인 필요" if nn else "확인 필요 (백두대간보호지역 자료 조회 실패)"
        g15 = sl.get("ge15")
        her = pro.get("heritage") or {}
        avoid = [
            {"label": "백두대간 및 정맥 보호지역", "value": r1},
            {"label": "생태경관보전지역, 야생생물보호구역, 습지보호지역, 상수원보호구역",
             "value": with_gap(("해당 (" + ", ".join(f"{e['title']}" for e in legal_in) + ")") if legal_in else "해당없음",
                               bool(legal_in), pro, prot_keys + ("forest_protect",))},
            {"label": "멸종위기야생생물 및 천연기념물",
             "value": "해당 (철새도래지 저촉)" if (pro.get("migratory") or {}).get("inside") else "추후 검토 필요"},
            {"label": "생태·자연도 1등급", "value": f"해당 (1등급 {pct(e1)})" if e1 > 0 else "해당없음" if eco_ok else eco_need},
            {"label": "생태·자연도 2등급이면서 식생보전등급",
             "value": f"추후 검토 필요 (2등급 {pct(e2)}, 식생보전등급 확인 필요)" if e2 > 0 else
             "해당없음" if eco_ok else eco_need},
            {"label": "경사도 15°이상이면서",
             "value": (f"검토 필요 (경사도 15°이상 {pct(g15)}{', 참고값' if ref_only else ''}, 식생보전등급 확인 필요)"
                       if g15 else "확인 필요 (경사도 미산정)" if g15 is None else "해당없음")},
            {"label": "지형변화지수", "value": "추후 검토 필요"},
            {"label": "문화재보호구역 등 경관보전",
             "value": "해당 (국가유산보호구역 저촉)" if her.get("inside")
             else ("해당 (생태경관보전지역 저촉)" if (pro.get("eco_landscape") or {}).get("inside")
                   else with_gap("해당없음", False, pro, ("heritage", "eco_landscape")))},
            {"label": "산사태위험 1,2등급지", "value": landslide_avoid(a.get("landslide"))},
        ]
        near1k = [pro[k] for k in prot_keys + ("baekdu",) if (pro.get(k) or {}).get("dist_m") is not None
                  and 0 < pro[k]["dist_m"] <= 1000]
        sv_keys = ("census", "inland_wetland")
        sv = [pro.get(k) for k in sv_keys]
        sv = sorted([s for s in sv if s and s.get("dist_m") is not None], key=lambda s: s["dist_m"])
        careful = [
            {"label": "2등급지(식생보전 IV등급)이면서 경사도 15°이하",
             "value": (f"검토 필요 (2등급 {pct(e2)}, 경사도 15° 미만 {pct(100 - g15) if g15 is not None else '확인 필요'})" if e2 > 0
                       else "해당없음" if eco_ok else eco_need)},
            {"label": "동물 이동로가 되는 주요 능선",
             "value": f"검토 필요 ({cross[0]['name']} 능선 통과)" if cross else "해당없음" if ridge_ok else ridge_need},
            {"label": "식생보전 III-IV등급의 양호한 산림", "value": "추후 검토 필요"},
            {"label": "산림 경계와 연접한 경작지",
             "value": f"경사도 20°이상인 지역 {pct(g20)}{'(참고값)' if ref_only else ''}" if g20 is not None else "확인 필요"},
            {"label": "입지회피 보호지역의 반경 1km",
             "value": with_gap(("해당 (" + ", ".join(f"{e['title']} {km(e['dist_m'])}" for e in near1k) + ")") if near1k
                               else "해당없음", bool(near1k), pro, prot_keys + ("baekdu",))},
            {"label": "인근에 서식하는 법정보호 야생생물", "value": "추후 조사 필요"},
            {"label": "무리를 지어 번식", "value": "추후 조사 필요"},
            {"label": "생태계변화관찰 지역",
             "value": with_gap(f"{sv[0]['title']}({sv[0]['name']})이 {sep(sv[0]['dist_m'])}하여 위치" if sv else "해당없음",
                               bool(sv), pro, sv_keys)},
            {"label": "능선부 좌우 일정 이격거리",
             "value": "해당 (능선부 50m 이내)" if any(e["dist_m"] <= 50 for e in (rid.get("items") or []))
             else "해당없음" if ridge_ok else ridge_need},
            {"label": "노두 등 특이지형", "value": "추후 현장조사 필요"},
            {"label": "토사유출로 인한 수질",
             "value": river_need if not river_ok and not wnear and lake_state(300) != "near"
             else runoff_value(bool(wnear), res, lake, lake_state(300))},
            {"label": "수려한 경관", "value": "해당없음"},
            {"label": "랜드마크",
             "value": f"검토 필요 ({her.get('name') or '국가유산'} {km(her['dist_m'])})"
             if her.get("dist_m") is not None and her["dist_m"] <= 1000
             else with_gap("해당없음", False, pro, ("heritage",))},
            {"label": "조망점에서 경관 시뮬레이션", "value": "추후 검토 필요"},
        ]
        if any(not v["value"].startswith(("해당없음", "추후", "확인")) for v in avoid):
            policy.append(" → ‘육상태양광발전사업 환경성평가 협의지침’에 의한 ‘입지를 회피해야 할 지역’ 검토 필요")
        bins = sl.get("bins") or {}
        b = [bins.get("0~5", 0), bins.get("5~10", 0), bins.get("10~15", 0), bins.get("15~20", 0),
             sum(v for k, v in bins.items() if k in ("20~25", "25~30", "30~90"))]
        out["slope_table"] = {"area": [f"{area * v / 100:,.0f}" for v in b] + [f"{area:,.0f}"],
                              "pct": [f"{v:.1f}" for v in b] + ["100.0"]}
        if not bins:                                  # 경사도를 산정하지 못함: 0% 로 쓰지 않는다
            out["slope_table"] = {"area": ["-"] * 5 + [f"{area:,.0f}"], "pct": ["-"] * 6}
        cap["slope"] = (f"  ‣ 평균 경사도 {sl.get('mean')}°" + (" (SRTM 30m 참고값, 정밀 DEM 분석 필요)" if ref_only else "")
                        if sl.get("mean") is not None else "  ‣ 경사도 확인 필요")
        c0 = (pro.get("census") or {})
        cap["census"] = (f" ‣ 대상지로부터 {sep(c0['dist_m'])}하여 ‘{c0.get('name')}’ 겨울철 조류 동시센서스 지역이 위치함"
                         if c0.get("dist_m") is not None else
                         " ‣ 겨울철 조류 동시센서스 지역 확인 필요 (자료 조회 실패)" if failed(c0) else
                         " ‣ 반경 내 겨울철 조류 동시센서스 지역 없음")
        cap["landslide"] = landslide_caption(a.get("landslide"))
        out.update(solar_avoid=avoid, solar_careful=careful)
        out["review"] = {"policy": policy or [" ․ 대상지는 중점검토대상지역에 해당하지 않는 것으로 조사됨"],
                         "nature": nature, "etc": (water + etc) or [" ․ -"]}
        return out

    out["review"] = {"policy": policy or [" ․ 대상지는 중점검토대상지역에 해당하지 않는 것으로 조사됨"],
                     "nature": nature, "water": water or [" ․ 해당없음"], "etc": etc or [" ․ -"]}
    return out
