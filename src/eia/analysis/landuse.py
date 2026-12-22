"""토지이용계획(지역지구) 현황 — 검토서 '1. 용도지역 현황' 표.

대상지가 걸친 필지(V-World 연속지적도)마다 토지이용계획(V-World NED getLandUseAttr)을 조회해 합치고,
'국토계획법에 따른 지역지구'와 '다른 법령에 따른 지역지구(<근거 법령>)'로 나눈다.
  - 포함·저촉만 쓴다. '접함'(경계에 닿기만 함)은 대상지에 걸린 것이 아니므로 뺀다.
  - 지정 날짜·세부 제한 내용은 이 API에 없으므로 쓰지 않는다.
  - 공공데이터포털 토지이용규제정보서비스·법령정보서비스 키는 지역지구 코드별 행위제한·법조문 조회용이라
    필지별 목록을 주지 않는다(PNU 조회 불가). 그래서 필지별 목록은 V-World, 법령 이름은 아래 대응표를 쓴다.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import shapely
from shapely.geometry import shape

from .. import config, gisio, vworld

NED = "https://api.vworld.kr/ned/data/getLandUseAttr"
MAX_PARCELS = 400            # 필지가 이보다 많으면 겹침 면적이 큰 순으로 이만큼만 조회
KEEP = ("포함", "저촉")

# 근거 법령 대응표: (지역지구명에 포함된 말, 법령 이름). 위에서부터 처음 맞는 것을 쓴다.
LAW_BY_NAME = [
    ("가축사육제한구역", "가축분뇨의 관리 및 이용에 관한 법률"),
    ("상대보호구역", "교육환경 보호에 관한 법률"),
    ("절대보호구역", "교육환경 보호에 관한 법률"),
    ("배출시설설치제한지역", "물환경보전법"),
    ("특별대책지역", "환경정책기본법"),
    ("상수원보호구역", "수도법"),
    ("사방지", "사방사업법"),
    ("보전산지", "산지관리법"),
    ("임업용산지", "산지관리법"),
    ("공익용산지", "산지관리법"),
    ("준보전산지", "산지관리법"),
    ("산지전용ㆍ일시사용제한지역", "산지관리법"),
    ("산지전용·일시사용제한지역", "산지관리법"),
    ("수원함양보호구역", "산림보호법"),
    ("산림유전자원보호구역", "산림보호법"),
    ("산림보호구역", "산림보호법"),
    ("산사태취약지역", "산림보호법"),
    ("백두대간보호지역", "백두대간 보호에 관한 법률"),
    ("성장관리권역", "수도권정비계획법"),
    ("개발제한구역", "개발제한구역의 지정 및 관리에 관한 특별조치법"),
    ("과밀억제권역", "수도권정비계획법"),
    ("자연보전권역", "수도권정비계획법"),
    ("국립수목원완충지역", "수목원ㆍ정원의 조성 및 진흥에 관한 법률"),
    ("폐기물매립시설", "폐기물관리법"),
    ("산업단지", "산업입지 및 개발에 관한 법률"),
    ("농공단지", "산업입지 및 개발에 관한 법률"),
    ("농업진흥구역", "농지법"),
    ("농업보호구역", "농지법"),
    ("문화재보호구역", "문화재보호법"),
    ("역사문화환경", "문화재보호법"),
    ("군사시설보호구역", "군사기지 및 군사시설 보호법"),
    ("비행안전구역", "군사기지 및 군사시설 보호법"),
    ("대공방어협조구역", "군사기지 및 군사시설 보호법"),
    ("자연공원", "자연공원법"),
    ("습지보호지역", "습지보전법"),
    ("야생생물", "야생생물 보호 및 관리에 관한 법률"),
    ("토지거래", "부동산 거래신고 등에 관한 법률"),
    ("소하천", "소하천정비법"),
    ("하천구역", "하천법"),
    ("하천보전구역", "하천법"),
    ("지하수보전구역", "지하수법"),
    ("급경사지", "급경사지 재해예방에 관한 법률"),
    ("자연재해위험", "자연재해대책법"),
    ("재해위험지구", "자연재해대책법"),
    ("도로구역", "도로법"),
    ("접도구역", "도로법"),
    ("철도보호지구", "철도안전법"),
    ("공항", "공항시설법"),
    ("매장문화재", "매장문화재 보호 및 조사에 관한 법률"),
    ("체육시설", "체육시설의 설치ㆍ이용에 관한 법률"),
    ("관광지", "관광진흥법"),
    ("관광단지", "관광진흥법"),
    ("온천", "온천법"),
    ("해안", "연안관리법"),
    ("어업", "수산자원관리법"),
    ("수산자원보호구역", "수산자원관리법"),
    ("광업", "광업법"),
    ("방재지구", "국토의 계획 및 이용에 관한 법률"),
]
NATIONAL_LAW = "국토의 계획 및 이용에 관한 법률"
# 용도지역(맨 위에 쓸 것)
ZONE_CODES = ("UQA", "UQB", "UQC", "UQD")


def pnus_of(parcel4326) -> list[tuple[str, float]]:
    """대상지와 겹치는 필지의 (PNU, 겹침면적㎡) — 큰 순."""
    site = gisio.reproject(parcel4326, "EPSG:4326", gisio.WORK_CRS)
    wkt = vworld.geom_filter(parcel4326)
    out: dict[str, float] = {}
    for f in vworld.get_features("LP_PA_CBND_BUBUN", wkt, size=1000):
        pnu = (f.get("properties") or {}).get("pnu")
        if not pnu:
            continue
        g = gisio.reproject(shape(f["geometry"]), "EPSG:4326", gisio.WORK_CRS)
        if not g.is_valid:
            g = g.buffer(0)
        a = site.intersection(g).area
        if a > 1:                                   # 1㎡ 이하는 경계선 오차
            out[pnu] = out.get(pnu, 0.0) + a
    return sorted(out.items(), key=lambda kv: -kv[1])


def _ned(pnu: str, key: str) -> list[dict]:
    q = urllib.parse.urlencode({"key": key, "pnu": pnu, "numOfRows": 300, "pageNo": 1, "format": "json"})
    last = None
    for k in range(3):
        try:
            with urllib.request.urlopen(f"{NED}?{q}", timeout=30) as r:
                d = json.loads(r.read())
            lu = d.get("landUses") or {}
            if "field" in lu:
                return lu["field"]
            if str(lu.get("totalCount", "0")) in ("0", ""):
                return []
            raise RuntimeError(str(d)[:200])
        except Exception as e:
            last = e
            time.sleep(0.6 * (k + 1))
    raise RuntimeError(config.mask(f"토지이용계획 조회 실패({pnu}): {type(last).__name__}: {last}")[:200])


def law_of(code: str, name: str) -> str | None:
    """근거 법령 이름. 국토계획법 지역지구(코드 UQ…)는 NATIONAL_LAW, 모르면 None."""
    if (code or "").startswith("UQ"):
        return NATIONAL_LAW
    for kw, law in LAW_BY_NAME:
        if kw in name:
            return law
    return None


def lookup(parcel4326) -> dict:
    """{'pnus': n, 'national': [이름...], 'other': [{name, law}], 'unknown_law': [이름...], 'source': str}"""
    key = config.api_key("vworld")
    pn = pnus_of(parcel4326)
    if not pn:
        raise RuntimeError("대상지와 겹치는 필지를 찾지 못했습니다 (V-World 연속지적도)")
    use = [p for p, _ in pn[:MAX_PARCELS]]
    with ThreadPoolExecutor(max_workers=6) as ex:
        rows = list(ex.map(lambda p: _ned(p, key), use))
    seen: dict[tuple[str, str], int] = {}
    for fields in rows:
        for x in fields:
            if x.get("cnflcAtNm") not in KEEP:
                continue
            k = (x.get("prposAreaDstrcCode") or "", x.get("prposAreaDstrcCodeNm") or "")
            if k[1]:
                seen[k] = seen.get(k, 0) + 1
    national, other, unknown = [], [], []
    for (code, name), _ in sorted(seen.items(), key=lambda kv: (not kv[0][0].startswith(ZONE_CODES), kv[0][0], kv[0][1])):
        law = law_of(code, name)
        if law == NATIONAL_LAW:
            national.append(name)
        else:
            other.append({"name": name, "law": law})
            if law is None:
                unknown.append(name)
    return {
        "pnus": len(use), "pnus_total": len(pn), "national": national, "other": other,
        "unknown_law": unknown,
        "source": "토지이용계획(V-World 토지이용계획속성, 지정 날짜 제외)",
    }


def analyze(p5186, p4326=None) -> dict:
    if p4326 is None:
        p4326 = gisio.reproject(p5186, gisio.WORK_CRS, "EPSG:4326")
    return lookup(p4326)
