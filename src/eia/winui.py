"""윈도우 기본 대화상자 (프로그램은 같은 PC에서 실행되므로 서버 쪽에서 띄운다).

폴더 선택은 윈도우 표준 창(IFileOpenDialog)을 쓴다. 주소창·내 PC·네트워크 어디로든 이동하고
'새 폴더'를 만들 수 있다. (예전의 SHBrowseForFolder 는 시작 폴더를 주면 그 아래로만 이동할 수 있었다.)
pywin32 에는 이 인터페이스가 없어 ctypes 로 직접 부른다.
"""
from __future__ import annotations

import ctypes
import os
import uuid
from ctypes import wintypes

CLSID_FILE_OPEN_DIALOG = "DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7"
IID_FILE_OPEN_DIALOG = "D57C7288-D4AD-4768-BE02-9D969532D960"
IID_SHELL_ITEM = "43826D1E-E718-42EE-BC55-A1E261C37BFE"
FOS_NOCHANGEDIR = 0x00000008
FOS_PICKFOLDERS = 0x00000020
FOS_FORCEFILESYSTEM = 0x00000040
SIGDN_FILESYSPATH = 0x80058000
CANCELLED = 0x800704C7                      # HRESULT_FROM_WIN32(ERROR_CANCELLED)

# 가상 함수표 순번: IUnknown(0~2) → IModalWindow(3) → IFileDialog(4~)
RELEASE, SHOW, SET_OPTIONS, GET_OPTIONS, SET_FOLDER, SET_TITLE, GET_RESULT = 2, 3, 9, 10, 12, 17, 20
ITEM_GET_DISPLAY_NAME = 5


def _guid(text: str):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _call(obj: ctypes.c_void_p, index: int, *args, check: bool = True) -> int:
    """COM 객체의 index 번째 메서드 호출. args 는 (자료형, 값) 쌍."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *[t for t, _ in args])
    hr = proto(vtbl[index])(obj, *[v for _, v in args]) & 0xFFFFFFFF
    if check and hr & 0x80000000:
        raise OSError(f"폴더 선택 창 오류 (0x{hr:08X})")
    return hr


def existing_folder(path: str | None) -> str | None:
    """path 또는 가장 가까운 상위의 실제 폴더. 없으면 None."""
    p = os.path.abspath(path) if path else ""
    while p and not os.path.isdir(p):
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent
    return p or None


def pick_folder(title: str = "폴더 선택", initial: str | None = None) -> str | None:
    """윈도우 폴더 선택 창. initial 은 처음 보여 줄 폴더일 뿐 이동 범위를 제한하지 않는다. 취소하면 None."""
    import pythoncom
    import win32gui

    ole32, shell32 = ctypes.OleDLL("ole32"), ctypes.WinDLL("shell32")
    shell32.SHCreateItemFromParsingName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_void_p)]
    shell32.SHCreateItemFromParsingName.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole32.CoTaskMemFree.restype = None

    pythoncom.CoInitialize()
    try:
        dialog = ctypes.c_void_p()
        ole32.CoCreateInstance(_guid(CLSID_FILE_OPEN_DIALOG), None, 1,          # 1 = 같은 프로세스
                               _guid(IID_FILE_OPEN_DIALOG), ctypes.byref(dialog))
        try:
            options = wintypes.DWORD()
            _call(dialog, GET_OPTIONS, (ctypes.POINTER(wintypes.DWORD), ctypes.byref(options)))
            _call(dialog, SET_OPTIONS,
                  (wintypes.DWORD, options.value | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_NOCHANGEDIR))
            _call(dialog, SET_TITLE, (wintypes.LPCWSTR, title))
            start = existing_folder(initial)
            if start:
                item = ctypes.c_void_p()
                if shell32.SHCreateItemFromParsingName(start, None, _guid(IID_SHELL_ITEM), ctypes.byref(item)) >= 0:
                    _call(dialog, SET_FOLDER, (ctypes.c_void_p, item), check=False)
                    _call(item, RELEASE, check=False)
            owner = win32gui.GetForegroundWindow()                              # 프로그램 창 위에 띄움
            hr = _call(dialog, SHOW, (wintypes.HWND, owner), check=False)
            if hr == CANCELLED:
                return None
            if hr & 0x80000000:
                raise OSError(f"폴더 선택 창 오류 (0x{hr:08X})")
            result = ctypes.c_void_p()
            _call(dialog, GET_RESULT, (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(result)))
            try:
                text = ctypes.c_void_p()
                _call(result, ITEM_GET_DISPLAY_NAME, (wintypes.DWORD, SIGDN_FILESYSPATH),
                      (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(text)))
                path = ctypes.wstring_at(text)
                ole32.CoTaskMemFree(text)
            finally:
                _call(result, RELEASE, check=False)
            return path if path and os.path.isdir(path) else None
        finally:
            _call(dialog, RELEASE, check=False)
    finally:
        pythoncom.CoUninitialize()
