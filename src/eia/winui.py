"""윈도우 기본 대화상자 (프로그램은 같은 PC에서 실행되므로 서버 쪽에서 띄운다)."""
from __future__ import annotations

import os


def pick_folder(title: str = "폴더 선택", initial: str | None = None) -> str | None:
    """윈도우 폴더 선택 창. 취소하면 None."""
    import pythoncom
    import win32com.client
    import win32gui

    pythoncom.CoInitialize()
    try:
        shell = win32com.client.Dispatch("Shell.Application")
        owner = win32gui.GetForegroundWindow()          # 프로그램 창 위에 띄움
        # 0x0001 파일시스템만, 0x0010 경로 입력란, 0x0040 새 대화상자(폴더 만들기 가능)
        root = initial if initial and os.path.isdir(initial) else 0
        folder = shell.BrowseForFolder(owner, title, 0x0001 | 0x0010 | 0x0040, root)
        if folder is None:
            return None
        path = folder.Self.Path
        return path if path and os.path.isdir(path) else None
    finally:
        pythoncom.CoUninitialize()
