from __future__ import annotations

import csv
import io
import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from urllib.request import Request, urlopen

from lantopo.branding import APP_NAME, ASSETS_DIR
from lantopo.i18n import tr

IEEE_OUI_URL = "https://standards-oui.ieee.org/oui/oui.txt"

BUILTIN_OUI_VENDORS = {
    "00000C": "Cisco Systems",
    "000142": "Cisco Systems",
    "000163": "Cisco Systems",
    "001185": "Cisco Systems",
    "001A2F": "Cisco Systems",
    "0023AB": "Cisco Systems",
    "0024C4": "Cisco Systems",
    "0050E2": "Cisco Systems",
    "00D0BA": "Cisco Systems",
    "F04A02": "Cisco Systems",
    "F872EA": "Cisco Systems",
    "001B17": "Palo Alto Networks",
    "001C73": "Aruba Networks",
    "6C3BE5": "HPE Aruba",
    "D8C7C8": "HPE Aruba",
    "000B86": "Aruba Networks",
    "000FE2": "H3C",
    "001882": "Huawei",
    "00259E": "Huawei",
    "446A2E": "Huawei",
    "A0F3C1": "TP-Link",
    "B0487A": "TP-Link",
    "C4E984": "TP-Link",
    "001E58": "D-Link",
    "00195B": "D-Link",
    "001B11": "D-Link",
    "000F3D": "Netgear",
    "00146C": "Netgear",
    "0026F2": "Netgear",
    "24A43C": "Ubiquiti",
    "788A20": "Ubiquiti",
    "FCECDA": "Ubiquiti",
    "00156D": "Ubiquiti",
    "E063DA": "Ubiquiti",
    "B4FB64": "Ubiquiti",
    "000C29": "VMware",
    "005056": "VMware",
    "080027": "Oracle VirtualBox",
    "00155D": "Microsoft Hyper-V",
    "3C5A37": "Samsung",
    "F4F5D8": "Google",
    "B827EB": "Raspberry Pi",
    "DCA632": "Raspberry Pi",
    "E45F01": "Raspberry Pi",
    "001B63": "Apple",
    "28CFDA": "Apple",
    "3C0754": "Apple",
    "F0D1A9": "Apple",
}

OUI_VENDORS = dict(BUILTIN_OUI_VENDORS)


def local_oui_path() -> Path:
    return local_oui_paths()[0]


def local_oui_paths() -> list[Path]:
    paths: list[Path] = []
    base = os.environ.get("APPDATA")
    if base:
        paths.append(Path(base) / APP_NAME / "oui_vendors.json")
        paths.append(Path(base) / "LanTopo" / "oui_vendors.json")
    local_base = os.environ.get("LOCALAPPDATA")
    if local_base:
        paths.append(Path(local_base) / APP_NAME / "oui_vendors.json")
        paths.append(Path(local_base) / "LanTopo" / "oui_vendors.json")
    paths.append(Path.home() / ".nettopo" / "oui_vendors.json")
    paths.append(Path.home() / ".lantopo" / "oui_vendors.json")
    paths.append(ASSETS_DIR / "oui_vendors.json")
    return list(dict.fromkeys(paths))


def load_local_oui_database() -> int:
    for path in local_oui_paths():
        try:
            if not path.exists():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        loaded = {
            str(prefix).upper(): str(vendor).strip()
            for prefix, vendor in data.items()
            if _is_oui_prefix(str(prefix)) and str(vendor).strip()
        }
        OUI_VENDORS.update(loaded)
        return len(loaded)
    return 0


def update_local_oui_database(
    url: str = IEEE_OUI_URL,
    cancelled: Callable[[], bool] | None = None,
) -> tuple[int, Path]:
    request = Request(url, headers={"User-Agent": f"{APP_NAME} OUI updater"})
    chunks: list[bytes] = []
    with urlopen(request, timeout=15) as response:
        while True:
            if cancelled and cancelled():
                raise RuntimeError(tr("Mise à jour OUI annulée"))
            chunk = response.read(256 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
    payload = b"".join(chunks).decode("utf-8", errors="replace")
    parsed = parse_ieee_oui(payload)
    if not parsed:
        raise ValueError(tr("La réponse IEEE ne contient aucune entrée OUI exploitable."))
    path = _first_writable_oui_path()
    if path is None:
        raise OSError(tr("Aucun emplacement local accessible pour écrire la base OUI."))
    path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    OUI_VENDORS.clear()
    OUI_VENDORS.update(BUILTIN_OUI_VENDORS)
    OUI_VENDORS.update(parsed)
    return len(parsed), path


def parse_ieee_oui(text: str) -> dict[str, str]:
    vendors: dict[str, str] = {}
    lines = text.splitlines()
    if lines and "," in lines[0]:
        vendors.update(_parse_ieee_csv(text))
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        match = re.match(r"^([0-9A-Fa-f]{2})[-:]?([0-9A-Fa-f]{2})[-:]?([0-9A-Fa-f]{2})\s+\((?:hex|base 16)\)\s+(.+)$", stripped)
        if match:
            prefix = "".join(match.group(index).upper() for index in range(1, 4))
            vendor = match.group(4).strip()
            if vendor:
                vendors[prefix] = vendor
            continue
        csv_match = re.match(r"^\"?([0-9A-Fa-f]{6})\"?,\"?([^\"]+)\"?", stripped)
        if csv_match and _is_oui_prefix(csv_match.group(1)):
            vendors[csv_match.group(1).upper()] = csv_match.group(2).strip()
    return vendors


def _parse_ieee_csv(text: str) -> dict[str, str]:
    vendors: dict[str, str] = {}
    try:
        reader = csv.DictReader(io.StringIO(text))
    except csv.Error:
        return vendors
    for row in reader:
        assignment = str(row.get("Assignment", "")).strip().upper()
        vendor = str(row.get("Organization Name", "")).strip()
        if _is_oui_prefix(assignment) and vendor:
            vendors[assignment] = vendor
    return vendors


def normalize_mac(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    candidates = (
        r"(?:0x)?([0-9a-fA-F]{12})",
        r"([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})",
        r"([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})",
        r"([0-9a-fA-F]{4}(?:\.[0-9a-fA-F]{4}){2})",
    )
    matched = next(
        (match for pattern in candidates if (match := re.fullmatch(pattern, text))),
        None,
    )
    if matched is None:
        return ""
    hex_chars = re.sub(r"[^0-9a-fA-F]", "", matched.group(1)).upper()
    return ":".join(hex_chars[index:index + 2] for index in range(0, 12, 2))


def oui_prefix(mac: str) -> str:
    normalized = normalize_mac(mac)
    if not normalized:
        return ""
    return re.sub(r"[^0-9A-F]", "", normalized.upper())[:6]


def vendor_for_mac(mac: str) -> str:
    prefix = oui_prefix(mac)
    return OUI_VENDORS.get(prefix, "OUI inconnu")


def _is_oui_prefix(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9A-Fa-f]{6}", value.strip()))


def _first_writable_oui_path() -> Path | None:
    for path in local_oui_paths():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            probe = path.parent / ".lantopo_write_test"
            probe.write_text("", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError:
            continue
        return path
    return None


load_local_oui_database()
