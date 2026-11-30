"""NAS 자동 탐색 단위 테스트 (임시 폴더로 드라이브를 흉내낸다)."""
import json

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
