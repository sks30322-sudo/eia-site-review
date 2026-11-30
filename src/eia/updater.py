"""GitHub Releases 기반 업데이트.

릴리스에 'eia-src.zip'(src 폴더 내용)을 올리면, 각 PC가 새 버전을 내려받아
DATA_DIR/update/src.new 에 준비해 두고, 다음 실행 때 bootstrap.pyw가 교체한다.
requirements.txt가 바뀌었으면 내려받은 직후 pip로 패키지를 설치한다.
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

from . import config

ASSET = "eia-src.zip"
UPDATE_DIR = config.DATA_DIR / "update"
STAGED = UPDATE_DIR / "src.new"
READY = UPDATE_DIR / "READY"


def _ver(s: str) -> tuple:
    s = s.strip().lstrip("vV")
    out = []
    for p in s.split("."):
        try:
            out.append(int("".join(ch for ch in p if ch.isdigit()) or 0))
        except ValueError:
            out.append(0)
    return tuple(out + [0] * (3 - len(out)))


def _get(url: str, timeout=15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "eia-site-review-updater",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check() -> dict | None:
    """새 버전이 있으면 {'version','url','notes'} 반환, 없으면 None."""
    repo = config.settings().get("update_repo")
    if not repo:
        return None
    d = json.loads(_get(f"https://api.github.com/repos/{repo}/releases/latest"))
    tag = d.get("tag_name", "")
    if _ver(tag) <= _ver(config.VERSION):
        return None
    asset = next((a for a in d.get("assets", []) if a["name"] == ASSET), None)
    if not asset:
        return None
    return {"version": tag.lstrip("vV"), "url": asset["browser_download_url"], "notes": d.get("body") or ""}


def stage(info: dict, log=print) -> Path:
    """새 버전을 내려받아 src.new에 풀고, 필요한 패키지를 설치한 뒤 READY 표시."""
    log(f"v{info['version']} 내려받는 중…")
    data = _get(info["url"], timeout=120)
    if STAGED.exists():
        shutil.rmtree(STAGED)
    STAGED.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(STAGED)
    if not (STAGED / "app.py").exists() or not (STAGED / "VERSION").exists():
        shutil.rmtree(STAGED, ignore_errors=True)
        raise RuntimeError("업데이트 파일 형식이 올바르지 않습니다.")
    new_req = (STAGED / "requirements.txt").read_text(encoding="utf-8") if (STAGED / "requirements.txt").exists() else ""
    cur_req_p = config.SRC_DIR / "requirements.txt"
    cur_req = cur_req_p.read_text(encoding="utf-8") if cur_req_p.exists() else ""
    if new_req and new_req != cur_req:
        log("필요한 패키지 설치 중…")
        py = Path(sys.executable)
        if py.name.lower() == "pythonw.exe":
            py = py.with_name("python.exe")
        r = subprocess.run([str(py), "-m", "pip", "install", "--no-warn-script-location", "-r",
                            str(STAGED / "requirements.txt")], capture_output=True, text=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            raise RuntimeError("패키지 설치 실패: " + r.stderr[-400:])
    READY.write_text(info["version"], encoding="utf-8")
    log("업데이트 준비 완료 — 프로그램을 다시 시작하면 적용됩니다.")
    return STAGED


def pending() -> str | None:
    return READY.read_text(encoding="utf-8").strip() if READY.exists() and STAGED.exists() else None
