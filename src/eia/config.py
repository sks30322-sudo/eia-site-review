"""설정.

- src/config.yaml : 레이어 레지스트리(배포·업데이트 대상)
- %LOCALAPPDATA%/EIA-SiteReview/settings.json : PC별 경로 (NAS, 양식, 출력, API 키 파일)
API 키는 파일에서 읽기만 하고 어디에도 기록하지 않는다.
"""
from __future__ import annotations

import glob as _glob
import json
import os
import urllib.parse
from functools import lru_cache
from pathlib import Path

import yaml

SRC_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = SRC_DIR / "config.yaml"
VERSION = (SRC_DIR / "VERSION").read_text(encoding="utf-8").strip() if (SRC_DIR / "VERSION").exists() else "dev"
DATA_DIR = Path(os.environ.get("EIA_DATA_DIR") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "EIA-SiteReview")
SETTINGS_PATH = DATA_DIR / "settings.json"

DEFAULTS = {
    "nas_root": r"Z:\00_Shared GIS Data",
    "fallback_root": "",                       # NAS에 없는 자료를 찾을 보조 폴더(선택)
    "vworld_key_file": r"{nas_root}\API Key\브이월드_회사계정_www.vworld.kr_건물통합정보.txt",
    "eco_key_file": r"{nas_root}\API Key\공공테이터포털_회사계정_data.go.kr_생태자연도.txt",
    "landslide_key_file": r"{nas_root}\API Key\생활안전정보_safemap.go.kr_산사태위험지도.txt",
    "intake_key_file": r"{nas_root}\API Key\*safetydata*.txt",       # 파일 이름이 바뀌어도 찾도록 * 사용
    "template": r"{nas_root}\..\00_자동화 보고서 양식\입지검토서 양식.hwpx",          # 골프장
    "template_general": r"{nas_root}\..\00_자동화 보고서 양식\2_입지검토 작성예시\일반사업_입지검토.hwpx",
    "template_solar": r"{nas_root}\..\00_자동화 보고서 양식\2_입지검토 작성예시\육상태양광_입지검토.hwpx",
    "output_dir": str(Path.home() / "Documents" / "환경입지검토"),
    "input_dir": "",                           # 대상지 shp를 고를 폴더(선택)
    "update_repo": "sks30322-sudo/eia-site-review",
    "check_updates": True,
}


@lru_cache(maxsize=1)
def load() -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


# ------------------------------------------------------------------ settings.json
_settings_cache: dict | None = None


def settings() -> dict:
    global _settings_cache
    if _settings_cache is None:
        s = dict(DEFAULTS)
        if SETTINGS_PATH.exists():
            try:
                s.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8-sig")))   # 메모장 BOM 허용
            except Exception:
                pass
        _settings_cache = s
        if not _exists(s["nas_root"]):            # 설정 경로가 없으면 NAS 자동 탐색
            found = detect_nas()
            if found:
                save_settings({"nas_root": found, "nas_autodetected": found})
    return _settings_cache


# ------------------------------------------------------------------ NAS 자동 탐색
NAS_FOLDER = "00_Shared GIS Data"
NAS_MARKERS = ("임상도", "API Key", "각종 보호지역 shp", "산줄기", "수질오염총량관리지역")


def _exists(p: str, timeout: float = 3.0) -> bool:
    """네트워크 경로가 끊겨 있어도 오래 멈추지 않도록 시간 제한을 둔 존재 확인."""
    if not p:
        return False
    import threading
    box = []
    t = threading.Thread(target=lambda: box.append(os.path.isdir(p)), daemon=True)
    t.start()
    t.join(timeout)
    return bool(box and box[0])


def is_nas_root(p: str) -> bool:
    return _exists(p) and sum(_exists(os.path.join(p, m), 2.0) for m in NAS_MARKERS) >= 2


DRIVE_REMOTE, DRIVE_FIXED, DRIVE_REMOVABLE = 4, 3, 2
SEARCH_DEPTH = 2                # 드라이브 최상위에서 몇 단계 아래까지 찾을지
SEARCH_SECONDS = 20.0           # 하위 폴더 탐색 시간 제한
SKIP_DIRS = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin",
             "system volume information", "appdata", "node_modules"}


def _drive_type(d: str) -> int:
    try:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(d)
    except Exception:
        return 0


def _drives() -> list[str]:
    """연결된 드라이브 목록 (네트워크 → 로컬 → 이동식 순)."""
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        ds = [f"{chr(65 + i)}:\\" for i in range(26) if mask >> i & 1]
        order = {DRIVE_REMOTE: 0, DRIVE_FIXED: 1, DRIVE_REMOVABLE: 2}
        ds = [d for d in ds if _drive_type(d) in order]
        return sorted(ds, key=lambda d: order[_drive_type(d)])
    except Exception:
        return []


def _subdirs(path: str) -> list[str]:
    try:
        with os.scandir(path) as it:
            return sorted(e.path for e in it if e.is_dir(follow_symlinks=False)
                          and not e.name.startswith((".", "$", "#", "@")) and e.name.lower() not in SKIP_DIRS)
    except OSError:
        return []


def _search_below(bases: list[str], name: str, accept, depth: int = SEARCH_DEPTH,
                  seconds: float = SEARCH_SECONDS) -> str | None:
    """bases 아래 1~depth단계 폴더 안에서 name 폴더를 찾는다 (얕은 곳부터, 시간 제한)."""
    import threading
    import time
    box: list = []
    deadline = time.monotonic() + seconds

    def run():
        level = list(bases)
        for _ in range(depth):
            nxt = []
            for parent in level:
                for sub in _subdirs(parent):
                    if time.monotonic() > deadline:
                        return
                    p = os.path.join(sub, name)
                    if os.path.isdir(p) and accept(p):
                        box.append(p)
                        return
                    nxt.append(sub)
            level = nxt

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds + 3)
    return os.path.normpath(box[0]) if box else None


def detect_nas(candidates: list[str] | None = None) -> str | None:
    """'00_Shared GIS Data' 폴더(표식 폴더 2개 이상 포함)를 찾아 경로 반환.
    드라이브 최상위를 먼저 보고, 없으면 네트워크 드라이브의 1~2단계 아래까지 찾는다."""
    roots_ = candidates if candidates is not None else _drives()
    for d in roots_:
        for p in (os.path.join(d, NAS_FOLDER), d):
            if is_nas_root(p):
                return os.path.normpath(p)
    deep = [d for d in roots_ if _exists(d) and (candidates is not None or _drive_type(d) == DRIVE_REMOTE)]
    return _search_below(deep, NAS_FOLDER, is_nas_root)


# ------------------------------------------------------------------ 양식 폴더 자동 탐색
TEMPLATE_FOLDER = "00_자동화 보고서 양식"          # GIS 폴더 바깥에 있어 따로 찾는다
_template_root_cache: dict = {}


def reset_search():
    """'다시 점검'·설정 저장 때 양식 폴더를 다시 찾는다."""
    _template_root_cache.clear()


def find_template_root(nas_root: str, candidates: list[str] | None = None) -> str | None:
    """양식 폴더 위치: GIS 폴더의 옆·안 → 드라이브 최상위 → 네트워크 드라이브 1~2단계 아래."""
    key = (nas_root, tuple(candidates) if candidates is not None else None)
    if key not in _template_root_cache:
        roots_ = candidates if candidates is not None else _drives()
        near = [os.path.join(os.path.dirname(os.path.normpath(nas_root)), TEMPLATE_FOLDER),
                os.path.join(nas_root, TEMPLATE_FOLDER)]
        found = next((p for p in near + [os.path.join(d, TEMPLATE_FOLDER) for d in roots_] if _exists(p)), None)
        if not found:
            deep = [d for d in roots_ if _exists(d) and (candidates is not None or _drive_type(d) == DRIVE_REMOTE)]
            found = _search_below(deep, TEMPLATE_FOLDER, lambda p: True)
        _template_root_cache[key] = os.path.normpath(found) if found else None
    return _template_root_cache[key]


def save_settings(new: dict):
    global _settings_cache
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    s = dict(settings())
    s.update(new)
    SETTINGS_PATH.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    _settings_cache = s
    api_endpoint_key.cache_clear()
    reset_search()


def _expand(v: str) -> str:
    return (v or "").replace("{nas_root}", settings()["nas_root"])


def roots() -> list[Path]:
    rs = [settings()["nas_root"], settings().get("fallback_root") or ""]
    return [Path(r) for r in rs if r]


# ------------------------------------------------------------------ 경로
def gis_path(rel) -> Path:
    """NAS 루트(이어서 보조 폴더)에서 존재하는 첫 경로. rel은 문자열 또는 목록."""
    rels = rel if isinstance(rel, list) else [rel]
    for root in roots():
        for r in rels:
            p = root / r
            if p.exists():
                return p
    return roots()[0] / rels[0]


def gis_glob(pattern: str) -> list[str]:
    out, seen = [], set()
    for root in roots():
        for f in sorted(_glob.glob(str(root / pattern))):
            k = os.path.basename(f)
            if k not in seen:
                seen.add(k)
                out.append(f)
    return out


def gis_files(patterns: list[str]) -> list[str]:
    """첫 번째로 파일이 있는 루트에서 패턴에 맞는 파일 전부 (폴더가 다르면 같은 이름도 모두 포함)."""
    for root in roots():
        found = sorted({f for p in patterns for f in _glob.glob(os.path.join(_glob.escape(str(root)), p))})
        if found:
            return found
    return []


def lake_files() -> list[str]:
    return gis_files(layer("lake")["globs"])


def contour_files() -> list[str]:
    """NAS 의 수치지형도 등고선(N3L_F0010000) shp. 없으면 빈 목록."""
    try:
        return gis_files(layer("contour")["globs"])
    except KeyError:
        return []


def stream_files() -> list[str]:
    return gis_files(layer("stream_line")["globs"])


TYPE_LABELS = {"general": "일반사업", "golf": "골프장", "solar": "육상태양광"}


def template_key(ptype: str = "golf") -> str:
    return "template" if ptype == "golf" else f"template_{ptype}"


def template_path(ptype: str = "golf") -> Path:
    """사업 유형별 양식 (골프장: 검토서 양식, 일반사업·육상태양광: NAS 작성예시)."""
    k = template_key(ptype)
    value = settings().get(k) or DEFAULTS[k]
    p = Path(os.path.normpath(_expand(value)))     # '{nas_root}\..\' 정리
    if _exists(str(p.parent)) and p.exists():
        return p
    parts = p.parts
    if TEMPLATE_FOLDER in parts:                   # 연결 방식이 달라 위치가 다르면 양식 폴더를 따로 찾는다
        root = find_template_root(settings()["nas_root"])
        if root:
            alt = Path(root, *parts[parts.index(TEMPLATE_FOLDER) + 1:])
            if alt.exists():
                return alt
    return p


def input_dir() -> Path | None:
    v = settings().get("input_dir")
    return Path(v) if v else None


def output_dir(site: str | None = None) -> Path:
    env = os.environ.get("EIA_OUTPUT_DIR")          # 테스트용
    d = Path(env) if env else Path(settings()["output_dir"])
    return d / site if site else d


def cache_dir(sub: str = "") -> Path:
    d = DATA_DIR / "cache" / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


def layer(key: str):
    return load()["layers"][key]


def radius(key: str) -> float:
    return float(load()["radius"][key])


# ------------------------------------------------------------------ API 키
ECO_ENDPOINT = "https://apis.data.go.kr/B553084/ecoapi/EcologyzmpService"


@lru_cache(maxsize=None)
def api_endpoint_key(name: str) -> tuple[str, str]:
    """키 파일(마지막 토큰=키, 'http'로 시작하는 토큰=엔드포인트) → (endpoint, key)."""
    env = os.environ.get(f"EIA_{name.upper()}_KEY")
    default_ep = ECO_ENDPOINT if name == "eco" else ""
    if env:
        return default_ep, env.strip()
    path = _expand(settings().get(f"{name}_key_file", ""))
    if "*" in path:                                  # 여러 개면 가장 최근에 고친 파일
        found = sorted(_glob.glob(path), key=os.path.getmtime)
        path = found[-1] if found else path
    if not path or not os.path.exists(path):
        raise RuntimeError(f"{name} API 키 파일을 찾을 수 없습니다 (설정 확인): {path}")
    toks = Path(path).read_text(encoding="utf-8-sig").split()
    if name == "intake":                             # '/V2/api/DSSP-IF-…?serviceKey=xxxx' 형태도 허용
        ep = next((t.split("?")[0] for t in toks if "DSSP-IF-" in t), "")
        if ep and not ep.startswith("http"):
            ep = "https://www.safetydata.go.kr/" + ep.lstrip("/")
    else:
        ep = next((t for t in toks if t.startswith("http")), default_ep)
    return ep, (toks[-1].strip() if toks else "")


def api_key(name: str) -> str:
    return api_endpoint_key(name)[1]



def mask(text: str) -> str:
    for n in ("vworld", "eco", "landslide", "intake"):
        try:
            k = api_key(n)
            if k:
                text = text.replace(k, "<KEY>").replace(urllib.parse.quote(k), "<KEY>")
        except Exception:
            pass
    return text


# ------------------------------------------------------------------ 진단
def diagnostics() -> list[tuple[str, bool, str]]:
    """(항목, 정상여부, 설명) — 설정 화면·첫 실행 점검용."""
    out = []
    nas = Path(settings()["nas_root"])
    auto = settings().get("nas_autodetected") == str(nas)
    out.append(("NAS 공유폴더", nas.exists(),
                str(nas) + (" (자동 탐색)" if auto else "") if nas.exists()
                else f"{nas} 없음 — NAS 연결(탐색기에서 열리는지) 확인 또는 설정에서 경로 지정"))
    try:
        k = api_key("vworld")
        out.append(("V-World API 키", bool(k), "키 파일 읽기 성공"))
    except Exception as e:
        out.append(("V-World API 키", False, str(e)))
    try:
        api_key("landslide")
        out.append(("산사태위험지도 API 키", True, "생활안전지도 WMS (육상태양광)"))
    except Exception as e:
        out.append(("산사태위험지도 API 키", False, str(e)))
    for pt, lab in TYPE_LABELS.items():
        t = template_path(pt)
        out.append((f"양식({lab})", t.exists(), str(t)))
    try:
        api_key("eco")
        out.append(("생태자연도 API 키", True, "국립생태원 WFS (실패 시 shp 대체)"))
    except Exception as e:
        eco = gis_glob(load()["layers"]["eco_glob"])
        out.append(("생태자연도", bool(eco), f"API 키 없음 → shp {len(eco)}개 사용" if eco else str(e)))
    for key, rel in (("임상도(gdb)", layer("forest_gdb")), ("산줄기", layer("ridge")["path"]),
                     ("소하천", layer("small_river")["path"])):
        p = gis_path(rel)
        out.append((key, p.exists(), str(p)))
    lakes = lake_files()
    out.append(("저수지·호소(수치지형도)", True,              # 없어도 동작: 해당 항목만 '확인 필요'
                f"N3A_E0052114 {len(lakes)}개" if lakes else
                "N3A_E0052114(호수/저수지) shp 없음 → 저수지 항목은 '확인 필요'. NAS 하천관련\\하천수계도 아래에 넣으세요"))
    spec = gis_files(layer("lake").get("spec_globs") or [])
    out.append(("저수지 유효저수량(CSV)", True,
                os.path.basename(sorted(spec)[-1]) if spec else
                "시설제원 CSV 없음 → 유효저수량은 '확인 필요'. NAS 하천관련\\저수지 폴더에 넣으세요"))
    topo = contour_files()
    out.append(("수치지형도 등고선(경사분석)", True,           # 없어도 동작: SRTM 30m 참고값
                f"N3L_F0010000 {len(topo)}개 → 10m×10m DEM 으로 경사 분석" if topo else
                "N3L_F0010000(등고선) shp 없음 → 경사는 SRTM 30m 참고값. NAS 지형도 폴더에 넣으면 10m×10m 로 분석"))
    streams = stream_files()
    out.append(("하천중심선(유하거리)", True,
                f"N3L_E0020000 {len(streams)}개" if streams else
                "N3L_E0020000(하천중심선) shp 없음 → 유하거리는 '확인 필요'. NAS 하천관련\\하천중심선 폴더에 넣으세요"))
    try:
        api_key("intake")
        out.append(("취·정수장 API 키", True, "재난안전데이터공유플랫폼 (유하거리 후보 조회)"))
    except Exception:
        out.append(("취·정수장 API 키", True,            # 없어도 동작: 취수장은 직접 입력
                    "키 파일 없음 → 취수장은 직접 입력. NAS API Key 폴더에 safetydata 키 파일을 넣으세요"))
    o = output_dir()
    out.append(("입지검토서 저장 위치", True, str(o)))
    return out
