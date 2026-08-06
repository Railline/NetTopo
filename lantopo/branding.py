from __future__ import annotations

import os
import sys
from pathlib import Path


APP_NAME = "NetTopo"
ORG_NAME = "NetTopo"

ROOT = Path(__file__).resolve().parent.parent
PROJECT_ASSETS_DIR = ROOT / "assets"
BUNDLED_ROOT = Path(getattr(sys, "_MEIPASS", ROOT))
BUNDLED_ASSETS_DIR = BUNDLED_ROOT / "assets"


def app_data_dir() -> Path:
    candidates: list[Path] = []
    for key in ("APPDATA", "LOCALAPPDATA"):
        base = os.environ.get(key)
        if base:
            candidates.append(Path(base) / APP_NAME)
    candidates.append(Path.home() / ".nettopo")
    candidates.append(ROOT / ".nettopo_data")
    for path in candidates:
        try:
            probe_dir = path / "assets" / "icons"
            probe_dir.mkdir(parents=True, exist_ok=True)
            probe = probe_dir / ".write_test"
            probe.write_text("", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError:
            continue
        return path
    return ROOT / ".nettopo_data"


USER_DATA_DIR = app_data_dir()
ASSETS_DIR = USER_DATA_DIR / "assets"
LOGO_SVG = ASSETS_DIR / "nettopo_logo.svg"
LOGO_PNG = ASSETS_DIR / "nettopo_logo.png"
LOGO_ICO = ASSETS_DIR / "nettopo_logo.ico"


def bundled_asset_path(name: str) -> Path:
    return BUNDLED_ASSETS_DIR / name


def project_asset_path(name: str) -> Path:
    return PROJECT_ASSETS_DIR / name


def app_logo_path() -> Path:
    for path in [
        LOGO_ICO,
        LOGO_SVG,
        bundled_asset_path("nettopo_logo.ico"),
        bundled_asset_path("nettopo_logo.svg"),
        project_asset_path("nettopo_logo.ico"),
        project_asset_path("nettopo_logo.svg"),
    ]:
        if path.exists():
            return path
    return LOGO_SVG
