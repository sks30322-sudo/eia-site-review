"""NAS 자동 탐색 단위 테스트 (임시 폴더로 드라이브를 흉내낸다)."""
import json

import os
import pytest
from eia import config


def _make_nas(root, markers=("임상도", "API Key", "산줄기")):
    for m in markers:
        (root / m).mkdir(parents=True)
    return root


def test_detect_subfolder(tmp_path):
    d1, d2 = tmp_path / "C", tmp_path / "Y"
    d1.mkdir()
    _make_nas(d2 / config.NAS_FOLDER)
    assert config.detect_nas([str(d1), str(d2)]) == str(d2 / config.NAS_FOLDER)


def test_detect_drive_root_mapped(tmp_path):
    d = _make_nas(tmp_path / "Z")            # 공유폴더 자체가 드라이브 최상위로 연결된 경우
    assert config.detect_nas([str(d)]) == str(d)


def test_requires_markers(tmp_path):
    d = tmp_path / "X"
    _make_nas(d / config.NAS_FOLDER, markers=("임상도",))   # 표식 1개뿐 → 오탐 방지
    assert config.detect_nas([str(d)]) is None


def test_settings_autodetect(tmp_path, monkeypatch):
    nas = _make_nas(tmp_path / "Y" / config.NAS_FOLDER)
    data = tmp_path / "data"
    data.mkdir()
    (data / "settings.json").write_text(json.dumps({"nas_root": str(tmp_path / "없는경로")}), encoding="utf-8")
    monkeypatch.setattr(config, "SETTINGS_PATH", data / "settings.json")
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "_drives", lambda: [str(tmp_path / "Y")])
    monkeypatch.setattr(config, "_settings_cache", None)
    s = config.settings()
    assert s["nas_root"] == str(nas)
    saved = json.loads((data / "settings.json").read_text(encoding="utf-8"))
    assert saved["nas_root"] == str(nas) and saved["nas_autodetected"] == str(nas)
    monkeypatch.setattr(config, "_settings_cache", None)


def _nas(base):
    root = base / "00_Shared GIS Data"
    for m in ("임상도", "API Key"):
        (root / m).mkdir(parents=True)
    return root


@pytest.mark.parametrize("sub", ["공유", "공유/부서"])
def test_found_one_or_two_levels_below(tmp_path, sub):
    root = _nas(tmp_path / sub)
    assert config.detect_nas([str(tmp_path)]) == os.path.normpath(str(root))


def test_not_searched_beyond_two_levels(tmp_path):
    _nas(tmp_path / "a" / "b" / "c")
    assert config.detect_nas([str(tmp_path)]) is None


def test_template_folder_found_separately(tmp_path, monkeypatch):
    """GIS 폴더만 따로 연결해 옆에 양식 폴더가 없어도, 다른 위치의 양식 폴더를 찾는다."""
    gis_drive = _nas(tmp_path / "gis_only")
    tpl = tmp_path / "share" / "부서" / config.TEMPLATE_FOLDER / "2_입지검토 작성예시"
    tpl.mkdir(parents=True)
    (tpl / "일반사업_입지검토.hwpx").write_bytes(b"x")
    monkeypatch.setattr(config, "_settings_cache", dict(config.DEFAULTS, nas_root=str(gis_drive)))
    monkeypatch.setattr(config, "_drives", lambda: [str(tmp_path / "share")])
    monkeypatch.setattr(config, "_drive_type", lambda d: config.DRIVE_REMOTE)
    config.reset_search()
    assert config.template_path("general") == tpl / "일반사업_입지검토.hwpx"
    assert not config.template_path("solar").exists()                  # 없는 파일은 만들어 내지 않음
    config.reset_search()


def test_custom_template_path_is_not_replaced(tmp_path, monkeypatch):
    custom = tmp_path / "내양식.hwpx"
    monkeypatch.setattr(config, "_settings_cache", dict(config.DEFAULTS, template_general=str(custom)))
    assert config.template_path("general") == custom

