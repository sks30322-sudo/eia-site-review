"""실행기: 업데이트 확인 → 내부 서버 시작 → 전용 창(Edge 앱 모드) 표시 → 창을 닫으면 서버 종료.

bootstrap.pyw 가 업데이트 교체 후 이 파일을 실행한다.
"""
from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))

from eia import config, updater  # noqa: E402

TITLE = "환경입지검토서 작성"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RUNFILE = config.DATA_DIR / "running.json"
LOG_DIR = config.DATA_DIR / "logs"


def msg(text: str, flags: int = 0x40) -> int:
    """윈도우 메시지 상자. 0x40=정보, 0x30=경고, 0x10=오류, 0x4=예/아니오(반환 6=예)."""
    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, flags)


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def healthy(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def python_exe() -> str:
    py = Path(sys.executable)
    if py.name.lower() == "pythonw.exe" and py.with_name("python.exe").exists():
        py = py.with_name("python.exe")
    return str(py)


def edge_exe() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if p.exists():
                return str(p)
    return None


def open_window(url: str) -> subprocess.Popen | None:
    edge = edge_exe()
    if not edge:
        webbrowser.open(url)
        return None
    prof = config.DATA_DIR / "window-profile"
    disable_translate(prof)
    return subprocess.Popen([edge, f"--app={url}", f"--user-data-dir={prof}", "--no-first-run",
                             "--no-default-browser-check", "--window-size=1440,960", "--lang=ko",
                             "--disable-sync", "--disable-features=Translate,TranslateUI,msImplicitSignin"])


def disable_translate(prof: Path):
    """전용 창 프로필에서 번역 제안·로그인 동기화 안내를 끈다 (Edge 시작 전에 설정 파일 수정)."""
    pref = prof / "Default" / "Preferences"
    try:
        d = json.loads(pref.read_text(encoding="utf-8")) if pref.exists() else {}
    except Exception:
        d = {}
    d.setdefault("translate", {})["enabled"] = False
    blocked = set(d.get("translate_blocked_languages") or []) | {"en", "ko"}
    d["translate_blocked_languages"] = sorted(blocked)
    d.setdefault("intl", {})["accept_languages"] = "ko-KR,ko,en"
    d.setdefault("signin", {})["allowed"] = False          # 전용 창에서는 Edge 로그인·동기화 안내 생략
    try:
        pref.parent.mkdir(parents=True, exist_ok=True)
        pref.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass                                   # 실행 중 잠금 등 — 다음 실행 때 다시 시도


def check_update() -> bool:
    """새 버전이 있으면 사용자에게 묻고 준비. 재시작이 필요하면 True."""
    if not config.settings().get("check_updates", True) or updater.pending():
        return False
    box = []

    def _run():
        try:
            box.append(updater.check())
        except Exception:
            box.append(None)
    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(8)                       # 오프라인이면 기다리지 않고 진행
    info = box[0] if box else None
    if not info:
        return False
    notes = (info.get("notes") or "").strip()[:600]
    ans = msg(f"새 버전 v{info['version']}이(가) 있습니다. (현재 v{config.VERSION})\n\n{notes}\n\n지금 업데이트할까요?",
              0x4 | 0x40)
    if ans != 6:
        return False
    try:
        updater.stage(info, log=lambda s: None)
        msg("업데이트를 내려받았습니다. 프로그램을 다시 시작합니다.")
        return True
    except Exception as e:
        msg(f"업데이트 실패: {e}\n기존 버전으로 실행합니다.", 0x30)
        return False


def restart():
    boot = SRC.parent / "bootstrap.pyw"
    pyw = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(pyw if pyw.exists() else sys.executable), str(boot)], creationflags=NOWIN)
    sys.exit(0)


def main():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    # 이미 실행 중이면 창만 하나 더 연다
    if RUNFILE.exists():
        try:
            port = json.loads(RUNFILE.read_text())["port"]
            if healthy(port):
                open_window(f"http://127.0.0.1:{port}")
                return
        except Exception:
            pass

    if check_update():
        restart()

    port = free_port()
    log = open(LOG_DIR / "server.log", "w", encoding="utf-8")
    server = subprocess.Popen(
        [python_exe(), "-m", "streamlit", "run", str(SRC / "app.py"),
         "--server.port", str(port), "--server.address", "127.0.0.1", "--server.headless", "true",
         "--browser.gatherUsageStats", "false", "--client.toolbarMode", "minimal",
         "--server.fileWatcherType", "none", "--server.maxUploadSize", "2000"],
        cwd=str(SRC), stdout=log, stderr=subprocess.STDOUT, creationflags=NOWIN)
    RUNFILE.write_text(json.dumps({"port": port, "pid": server.pid}))
    try:
        for _ in range(240):
            if healthy(port):
                break
            if server.poll() is not None:
                raise RuntimeError("내부 서버가 시작되지 않았습니다.")
            time.sleep(0.5)
        else:
            raise RuntimeError("내부 서버 응답 시간 초과")
        win = open_window(f"http://127.0.0.1:{port}")
        if win is not None:
            win.wait()
            # Edge가 기존 프로세스에 창을 넘긴 경우: 창이 모두 닫힐 때까지 프로필 잠금 감시
            lock = config.DATA_DIR / "window-profile" / "lockfile"
            while lock.exists():
                try:
                    lock.unlink()
                    break
                except OSError:
                    time.sleep(1.5)
        else:
            server.wait()
    except Exception as e:
        msg(f"실행 오류: {e}\n로그: {LOG_DIR / 'server.log'}", 0x10)
    finally:
        try:
            server.terminate()
        except Exception:
            pass
        RUNFILE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
