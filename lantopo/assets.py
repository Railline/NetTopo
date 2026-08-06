from __future__ import annotations

from hashlib import sha1
from pathlib import Path
from shutil import copy2
from urllib.parse import urlparse
from urllib.request import urlopen

from lantopo.branding import ASSETS_DIR, BUNDLED_ASSETS_DIR, PROJECT_ASSETS_DIR

ICONS_DIR = ASSETS_DIR / "icons"
ICON_CACHE_DIR = ASSETS_DIR / "icon_cache"
SUPPORTED_ICON_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}


def ensure_asset_dirs() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    ICON_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    seed_user_assets()


def seed_user_assets() -> None:
    for source_dir in [BUNDLED_ASSETS_DIR, PROJECT_ASSETS_DIR]:
        if not source_dir.exists():
            continue
        for name in ["nettopo_logo.svg", "nettopo_logo.png", "nettopo_logo.ico"]:
            source = source_dir / name
            target = ASSETS_DIR / name
            if source.exists() and not target.exists():
                copy2(source, target)
        source_icons = source_dir / "icons"
        if not source_icons.exists():
            continue
        for source in source_icons.iterdir():
            target = ICONS_DIR / source.name
            if (
                source.is_file()
                and source.suffix.lower() in SUPPORTED_ICON_EXTENSIONS
                and not target.exists()
            ):
                copy2(source, target)


def list_icons() -> list[Path]:
    ensure_asset_dirs()
    return sorted(
        path for path in ICONS_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in SUPPORTED_ICON_EXTENSIONS
    )


def icon_label(path: Path) -> str:
    return path.stem.replace("_", " ").replace("-", " ")


def suggested_icon_for_node(role: str = "", name: str = "", model: str = "", device_class: str = "") -> Path | None:
    icons = list_icons()
    if not icons:
        return None
    haystack = " ".join([role, name, model, device_class]).lower()
    candidates: list[tuple[int, Path]] = []
    for path in icons:
        icon_name = path.stem.lower().replace("_", " ").replace("-", " ")
        score = _icon_score(icon_name, haystack)
        if score:
            candidates.append((score, path))
    if not candidates:
        return None
    return sorted(candidates, key=lambda item: (-item[0], item[1].name.lower()))[0][1]


def _icon_score(icon_name: str, haystack: str) -> int:
    groups = [
        (90, {"switch", "commutateur", "access", "distribution", "core"}),
        (85, {"routeur", "router", "firewall", "gateway", "pare feu"}),
        (80, {"wifi", "wi fi", "wireless", "ap", "access point", "point wifi"}),
        (75, {"portable", "laptop", "notebook"}),
        (70, {"pc", "poste", "desktop", "ordinateur", "endpoint", "terminal"}),
        (65, {"server", "serveur"}),
    ]
    score = 0
    for weight, keywords in groups:
        icon_matches = any(keyword in icon_name for keyword in keywords)
        node_matches = any(keyword in haystack for keyword in keywords)
        if icon_matches and node_matches:
            score = max(score, weight)
    wifi_terms = {"wifi", "wi fi", "wireless", "access point", "point wifi"}
    if any(term in icon_name for term in wifi_terms) and any(term in haystack for term in wifi_terms):
        score = max(score, 110)
    for token in icon_name.split():
        if len(token) >= 3 and token in haystack:
            score = max(score, 50)
    return score


def resolve_icon_path(value: str) -> Path | None:
    if not value:
        return None

    parsed = urlparse(value)
    if parsed.scheme in {"http", "https"}:
        return cached_icon_url(value)

    path = Path(value)
    if path.exists():
        return path
    icon_path = ICONS_DIR / value
    return icon_path if icon_path.exists() else None


def cache_icon_url(url: str) -> Path | None:
    ensure_asset_dirs()
    parsed = urlparse(url)
    suffix = Path(parsed.path).suffix.lower()
    if suffix not in SUPPORTED_ICON_EXTENSIONS:
        suffix = ".png"
    target = ICON_CACHE_DIR / f"{sha1(url.encode('utf-8')).hexdigest()}{suffix}"
    if target.exists():
        return target
    try:
        with urlopen(url, timeout=6) as response:
            target.write_bytes(response.read())
    except OSError:
        return None
    return target


def cached_icon_url(url: str) -> Path | None:
    parsed = urlparse(url)
    suffix = Path(parsed.path).suffix.lower()
    if suffix not in SUPPORTED_ICON_EXTENSIONS:
        suffix = ".png"
    target = ICON_CACHE_DIR / f"{sha1(url.encode('utf-8')).hexdigest()}{suffix}"
    return target if target.exists() else None
