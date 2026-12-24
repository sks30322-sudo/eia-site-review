"""프로젝트 상태 저장/불러오기: 4. 결과물/{대상지}/project.json"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from shapely.geometry import mapping, shape

from . import config
from .rules.engine import drop_reservoir_claims

PROJECT_TYPES = config.TYPE_LABELS          # general / golf / solar


@dataclass
class Project:
    site: str                                  # 결과 폴더명 (예: ○○면 ○○리)
    address: str = ""                          # 대표 주소 (표지·개요)
    addresses: list = field(default_factory=list)
    project_type: str = "golf"
    area_m2: float = 0.0
    zoning: str = ""
    date: str = ""
    parcel: dict | None = None                 # GeoJSON(4326)
    analysis: dict = field(default_factory=dict)
    manual: dict = field(default_factory=dict)  # intake_dist_m, intake_name, heritage …
    map_settings: dict = field(default_factory=dict)
    maps: dict = field(default_factory=dict)    # key → jpg 경로
    map_style: dict = field(default_factory=dict)  # key → 그린 때의 도면 양식 번호(maps.MAP_STYLE)
    content: dict | None = None                 # 편집된 문구
    updated: str = ""

    # ----------------------------------------------------------
    @property
    def dir(self) -> Path:
        return config.output_dir(self.site)

    @property
    def map_dir(self) -> Path:
        return self.dir / "지도이미지"

    @property
    def hwpx_path(self) -> Path:
        return self.dir / f"{file_name(self.address or self.site)}_환경입지검토서.hwpx"

    @property
    def geom(self):
        return shape(self.parcel) if self.parcel else None

    def set_geom(self, g4326) -> bool:
        """대상지 경계 지정. 경계가 달라졌으면 이전 경계로 만든 분석·도면·문구를 비우고 True.
        비우기 전 내용은 프로젝트 폴더에 project_경계변경전_*.json 으로 보관한다. 직접 입력한 분석 옵션은 남긴다."""
        old = self.geom
        if old is not None and old.equals(g4326):
            return False
        cleared = bool(self.analysis or self.maps or self.content)
        if cleared:
            self.dir.mkdir(parents=True, exist_ok=True)
            stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            (self.dir / f"project_경계변경전_{stamp}.json").write_text(self._json(), encoding="utf-8")
        self.parcel = mapping(g4326)
        self.analysis, self.maps, self.map_style, self.map_settings, self.content = {}, {}, {}, {}, None
        if old is not None:
            self.area_m2 = 0.0
            if self.manual.pop("zoning_auto", None):      # 자동 조회한 용도지역도 이전 경계의 값
                self.zoning = ""
        return cleared

    def _json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=1, default=str)

    def info(self) -> dict:
        return dict(address=self.address, area_m2=self.area_m2, zoning=self.zoning, date=self.date,
                    project_type=self.project_type)

    def save(self) -> Path:
        self.updated = dt.datetime.now().isoformat(timespec="seconds")
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.dir / "project.json"
        p.write_text(self._json(), encoding="utf-8")
        return p

    @classmethod
    def load(cls, site: str) -> "Project":
        p = config.output_dir(site) / "project.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        pj = cls(**known)
        drop_reservoir_claims(pj.analysis, pj.content)        # 이전 버전의 잘못된 저수지 값 보정
        return pj

    @staticmethod
    def exists(site: str) -> bool:
        return (config.output_dir(site) / "project.json").is_file()

    @staticmethod
    def list_sites(hidden: bool = False) -> list[str]:
        """저장 위치의 프로젝트 목록. hidden=True 면 목록에서 삭제한 것만."""
        off = set(config.settings().get("hidden_projects") or [])
        return sorted(p.parent.name for p in config.output_dir().glob("*/project.json")
                      if (_key(p.parent.name) in off) == hidden)

    @staticmethod
    def set_hidden(site: str, hidden: bool) -> None:
        """목록에서만 빼거나 다시 넣는다. 작업 폴더와 파일은 건드리지 않고 이 PC 설정에만 기록."""
        off = set(config.settings().get("hidden_projects") or [])
        new = off | {_key(site)} if hidden else off - {_key(site)}
        if new != off:
            config.save_settings({"hidden_projects": sorted(new)})


BAD_CHARS = r'<>:"/\|?*'                    # 윈도우 파일 이름에 쓸 수 없는 글자


def file_name(s: str) -> str:
    """주소를 파일 이름으로. 쓸 수 없는 글자는 '_'."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", s).strip()


def _key(site: str) -> str:
    return os.path.normcase(os.path.abspath(config.output_dir(site)))
