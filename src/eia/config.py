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
    "template": r"{nas_root}\양식\검토서 양식.hwpx",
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
                s.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
            except Exception:
                pass
        _settings_cache = s
    return _settings_cache


def save_settings(new: dict):
    global _settings_cache
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    s = dict(settings())
    s.update(new)
    SETTINGS_PATH.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    _settings_cache = s
    api_endpoint_key.cache_clear()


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


def template_path() -> Path:
    return Path(_expand(settings()["template"]))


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
    if not path or not os.path.exists(path):
        raise RuntimeError(f"{name} API 키 파일을 찾을 수 없습니다 (설정 확인): {path}")
    toks = Path(path).read_text(encoding="utf-8").split()
    ep = next((t for t in toks if t.startswith("http")), default_ep)
    return ep, (toks[-1].strip() if toks else "")


def api_key(name: str) -> str:
    return api_endpoint_key(name)[1]



def mask(text: str) -> str:
    for n in ("vworld", "eco"):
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
    out.append(("NAS 공유폴더", nas.exists(), str(nas)))
    try:
        k = api_key("vworld")
        out.append(("V-World API 키", bool(k), "키 파일 읽기 성공"))
    except Exception as e:
        out.append(("V-World API 키", False, str(e)))
    t = template_path()
    out.append(("검토서 양식(hwpx)", t.exists(), str(t)))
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
    o = output_dir()
    out.append(("결과 저장 폴더", True, str(o)))
    return out
