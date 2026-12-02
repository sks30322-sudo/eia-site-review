"""취·정수장 위치: 재난안전데이터공유플랫폼(safetydata.go.kr) '취정수장' 오픈API.

자료의 한계 (판정 문구에 반영한다)
  - 항목은 주소·전화번호·취득일·관리번호뿐이다. 시설명이 없고 **취수장과 정수장이 구분되지 않는다.**
  - 좌표가 없어 V-World 지오코딩으로 위치를 정한다. 번지를 못 찾으면 같은 리·동의 다른 번지로 근사한다.
  - 취득일이 2014년이라 이후 신설·폐지가 반영되지 않았을 수 있다.
따라서 이 자료만으로는 '해당없음'을 판정하지 않는다.

속도: 전체 주소를 변환하면 몇 분 걸리므로 대상지 주변 시·군·구의 주소만 변환하고 결과를 PC에 저장한다.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from shapely.geometry import Point

from .. import config, gisio, vworld

HOST = "https://www.safetydata.go.kr"
DEFAULT_PATH = "/V2/api/DSSP-IF-10569"
SEARCH_M = 15000.0                      # 기준(상류 15km). 유하거리는 직선거리보다 짧지 않으므로 직선 15km 까지만 본다
DISTRICT_MARGIN_M = 2000.0              # 시·군·구를 고를 때의 여유 (근사 위치 대비)
PAGE_SIZE = 1000
CACHE_DAYS = 30
GEOCODE_RULE = 2                        # 주소 정리 규칙을 바꾸면 올린다
SOURCE = "재난안전데이터공유플랫폼 취정수장"

# 전화 지역번호 → 시도 (시도명이 없는 주소의 동명 시·군·읍면 구분용)
AREA_SIDO = {"02": "서울특별시", "031": "경기도", "032": "인천광역시", "033": "강원특별자치도", "041": "충청남도",
             "042": "대전광역시", "043": "충청북도", "044": "세종특별자치시", "051": "부산광역시", "052": "울산광역시",
             "053": "대구광역시", "054": "경상북도", "055": "경상남도", "061": "전라남도", "062": "광주광역시",
             "063": "전북특별자치도", "064": "제주특별자치도"}
SIDO_PREFIX = re.compile(r"^(서울|부산|대구|인천|광주(?!시)|대전|울산|세종|경기|강원|충청[남북]|충[남북]|전라[남북]|전[남북]|"
                         r"경상[남북]|경[남북]|제주(?!시))(특별자치시|특별자치도|특별시|광역시|시|도)?(?=\s|$)")
# 2014년 이후 이름이 바뀐 시·군
RENAMED = {"청원군": "청주시", "여주군": "여주시", "당진군": "당진시", "연기군": "세종특별자치시", "포천군": "포천시",
           "양주군": "양주시"}


def sido_from_tel(tel: str) -> str | None:
    m = re.match(r"(02|0\d\d)", re.sub(r"[^\d-]", "", tel or ""))
    return AREA_SIDO.get(m.group(1)) if m else None


def modern_names(a: str) -> str:
    """없어진 시·군 이름을 현재 이름으로."""
    a = re.sub(r"^(?:\S*(?:충남|충청남도)\s+)?연기군(?=\s|$)", "세종특별자치시", a)
    for old, new in RENAMED.items():
        a = re.sub(rf"(?<![가-힣]){old}(?=\s|$)", new, a)
    return a


def paren_parcel(text: str) -> str | None:
    """'…구 ○○로 273 (△△동 701번지)' → '…구 △△동 701' (도로명 뒤 괄호의 지번)."""
    m = re.match(r"^(.*?)\(([^)]*)\)?", (text or "").replace("번지", " "))
    if not m:
        return None
    inner = re.search(r"([가-힣]+\d*(?:동|리|가))\s*(산?\s*\d+(?:-\d+)?)", m.group(2))
    if not inner:
        return None
    words = m.group(1).split()
    last = max((n for n, w in enumerate(words) if re.fullmatch(r"[가-힣]+[시군구읍면]", w)), default=-1)
    if last < 0:
        return None
    return clean_address(" ".join(words[:last + 1] + [inner.group(1), inner.group(2)]))


def clean_address(text: str) -> str:
    a = re.sub(r"\([^)]*\)?", " ", text or "").replace("번지", " ")
    a = re.sub(r"산\s*0(-0)?(?!\d)|외\s*\d+\s*필지|일원", " ", a)
    a = re.sub(r"\s+", " ", a).strip()
    a = re.sub(r"^(부산|대구|인천|대전|울산)\s*(시\s+|\s)(광역시\s+)?", r"\1광역시 ", a)
    a = re.sub(r"^광주\s+광역시(?=\s)|^광주시(?=\s+\S+구)", "광주광역시", a)
    a = re.sub(r"^서울시(?=\s)", "서울특별시", a)
    a = re.sub(r"^강원도(?=\s)", "강원특별자치도", a)
    a = re.sub(r"^(전북|전라북도)(?=\s)", "전북특별자치도", a)
    return modern_names(a)


def short_sido(name: str) -> str:
    """'충청남도'·'충남' → '충남'."""
    n = (name or "").strip()
    if len(n) >= 3 and n[:2] in ("충청", "전라", "경상"):
        return n[0] + n[2]
    return n[:2]


def district_tokens(address: str) -> list[str]:
    rest = SIDO_PREFIX.sub("", address).strip()
    out = []
    for word in rest.split()[:2]:
        if re.fullmatch(r"[가-힣]+[시군구]", word):
            out.append(word)
    return out


def may_be_near(record: dict, sidos: set, districts: set) -> bool:
    """주소만으로 대상지 주변 시·군·구에 있을 수 있는지 (확실히 먼 것만 제외)."""
    a = clean_address(record.get("ADDR"))
    m = SIDO_PREFIX.match(a)
    if m and short_sido(m.group(1)) not in sidos:
        return False
    tokens = district_tokens(a)
    if tokens:
        return any(t in districts for t in tokens)
    sido = m.group(1) if m else sido_from_tel(record.get("TELNO"))
    return sido is None or short_sido(sido) in sidos


def nearby_districts(p5186, radius: float) -> tuple[set, set]:
    box = gisio.reproject(p5186.buffer(radius).envelope, gisio.WORK_CRS, "EPSG:4326").bounds
    feats = vworld.get_features("LT_C_ADSIGG_INFO", "BOX({:.6f},{:.6f},{:.6f},{:.6f})".format(*box))
    sidos, districts = set(), set()
    for f in feats:
        words = str(f["properties"].get("full_nm") or "").split()
        if words:
            sidos.add(short_sido(words[0]))
            districts.update(words[1:] or words)
    if not districts:
        raise RuntimeError("대상지 주변 시·군·구 경계를 조회하지 못함")
    return sidos, districts


# ------------------------------------------------------------------ 목록 (API)
def endpoint_key() -> tuple[str, str]:
    """키 파일: 호출 주소(DSSP-IF-… 가 든 토큰, 있으면)와 키(마지막 토큰)."""
    ep, key = config.api_endpoint_key("intake")
    if not key:
        raise RuntimeError("취·정수장 API 키 파일이 비어 있습니다")
    return ep or HOST + DEFAULT_PATH, key


def _fetch_page(url: str) -> dict:
    last = None
    for k in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "eia-site-review"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            last = e
            time.sleep(1.5 * (k + 1))
    raise RuntimeError(config.mask(f"취·정수장 API 호출 실패: {type(last).__name__}: {last}"))


def fetch_records() -> list[dict]:
    ep, key = endpoint_key()
    rows: list[dict] = []
    for page in range(1, 51):
        d = _fetch_page(ep + "?serviceKey=" + urllib.parse.quote(key, safe="%") + "&"
                        + urllib.parse.urlencode({"pageNo": page, "numOfRows": PAGE_SIZE, "returnType": "json"}))
        head = d.get("header") or {}
        if head.get("resultCode") != "00":
            raise RuntimeError(config.mask(f"취·정수장 API 오류: {head.get('resultCode')} "
                                           f"{head.get('resultMsg')} {head.get('errorMsg') or ''}"))
        body = d.get("body") or []
        rows += body
        if not body or len(rows) >= int(d.get("totalCount") or 0):
            break
    if not rows:
        raise RuntimeError("취·정수장 API 응답에 자료가 없습니다")
    return rows


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_records() -> tuple[list[dict], bool]:
    """(목록, 저장본 사용 여부). 30일 동안은 저장본을 쓰고, 갱신에 실패하면 이전 저장본을 쓴다."""
    path = config.cache_dir("intake") / "records.json"
    saved = _read_json(path)
    if saved and time.time() - saved.get("fetched", 0) < CACHE_DAYS * 86400:
        return saved["rows"], False
    try:
        rows = fetch_records()
    except Exception:
        if saved:
            return saved["rows"], True
        raise
    path.write_text(json.dumps({"fetched": time.time(), "rows": rows}, ensure_ascii=False), encoding="utf-8")
    return rows, False


# ------------------------------------------------------------------ 위치 (지오코딩)
class LookupFailed(RuntimeError):
    """일시적 조회 오류 (저장하지 않고 다음에 다시 시도)."""


def _geocode(query: str):
    for k in range(3):
        try:
            return vworld.geocode(query)
        except Exception:
            time.sleep(1.0 * (k + 1))
    raise LookupFailed(query)


def _parcel_center(lon: float, lat: float):
    """좌표가 든 연속지적 필지의 중심 (경도, 위도). 필지가 없으면 None, 조회 오류는 LookupFailed."""
    from shapely.geometry import shape
    for k in range(3):
        try:
            feats = vworld.get_features("LP_PA_CBND_BUBUN", f"POINT({lon} {lat})", size=10)
            break
        except Exception:
            time.sleep(1.0 * (k + 1))
    else:
        raise LookupFailed(f"{lon},{lat}")
    if not feats:
        return None
    c = shape(feats[0]["geometry"]).centroid
    return c.x, c.y


def locate(address: str, tel: str = ""):
    """주소 → (경도, 위도, 근사 여부). 좌표는 그 주소 지적 필지의 중심.
    필지를 못 찾았거나 같은 리·동의 다른 번지로 대신한 경우 근사 여부가 True. 위치를 못 찾으면 None."""
    sido = sido_from_tel(tel)
    queries = []
    for a in filter(None, (clean_address(address), paren_parcel(address))):
        queries += [a] if SIDO_PREFIX.match(a) or not sido else [f"{sido} {a}", a]
    for q in queries:
        p = _geocode(q)
        if p:
            c = _parcel_center(*p)
            return (c[0], c[1], False) if c else (p[0], p[1], True)
    for q in queries:                                   # 같은 리·동의 다른 번지로 근사
        m = re.match(r"(.*?[가-힣]+?)\d*(리|동|가)(?=\s|\d|$|산)", q)
        if not m:
            continue
        village = m.group(1) + m.group(2)
        for lot in ("1", "100", "산1"):
            p = _geocode(f"{village} {lot}")
            if p:
                c = _parcel_center(*p) or p
                return c[0], c[1], True
    return None


def locate_all(records: list[dict]) -> tuple[dict, int]:
    """{(주소, 전화): 위치 또는 None} 와 일시 오류 건수. 성공·'없음' 결과는 저장해 다시 쓴다."""
    path = config.cache_dir("intake") / f"geocode_v{GEOCODE_RULE}.json"
    cache = _read_json(path) or {}
    keys = {(r.get("ADDR") or "", r.get("TELNO") or "") for r in records}
    todo = [k for k in keys if "|".join(k) not in cache]
    errors = 0

    def one(k):
        try:
            return k, locate(*k), True
        except LookupFailed:
            return k, None, False

    if todo:
        with ThreadPoolExecutor(3) as ex:
            for k, pos, ok in ex.map(one, todo):
                if ok:
                    cache["|".join(k)] = pos
                else:
                    errors += 1
        path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return {k: cache.get("|".join(k)) for k in keys}, errors


def nearby(p5186, search_m: float = SEARCH_M) -> dict:
    """대상지에서 직선 search_m 이내의 취·정수장 시설(가까운 순)."""
    rows, stale = load_records()
    sidos, districts = nearby_districts(p5186, search_m + DISTRICT_MARGIN_M)
    cand = [r for r in rows if may_be_near(r, sidos, districts)]
    found, errors = locate_all(cand)
    items, seen, unlocated = [], set(), []
    for r in cand:
        addr = (r.get("ADDR") or "").strip()
        pos = found.get((r.get("ADDR") or "", r.get("TELNO") or ""))
        if not pos:
            if addr not in unlocated:
                unlocated.append(addr)
            continue
        lon, lat, approx = pos
        xy = gisio.reproject(Point(lon, lat), "EPSG:4326", gisio.WORK_CRS)
        straight = p5186.distance(xy)
        spot = (round(lon, 4), round(lat, 4))
        if straight > search_m or spot in seen:
            continue
        seen.add(spot)
        items.append({"address": addr, "lonlat": [round(lon, 6), round(lat, 6)], "xy": [xy.x, xy.y],
                      "straight_m": round(straight), "approx": bool(approx)})
    items.sort(key=lambda i: i["straight_m"])
    years = sorted({str(r.get("ACQS_YMD") or "")[:4] for r in rows} - {""})
    return {"items": items, "unlocated": unlocated, "errors": errors, "total": len(rows), "checked": len(cand),
            "year": "~".join(dict.fromkeys(years[:1] + years[-1:])), "stale": stale}
