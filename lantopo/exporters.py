from __future__ import annotations

from html import escape
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PySide6.QtCore import QRectF, QSize
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QGraphicsScene

from lantopo.branding import APP_NAME
from lantopo.i18n import tr
from lantopo.models import Link, Node, Topology, node_ip_text
from lantopo.oui import normalize_mac, vendor_for_mac
from lantopo.ui.theme import CANVAS_BACKGROUND


def export_scene_png(scene: QGraphicsScene, path: str | Path) -> None:
    rect = _export_rect(scene)
    scale = min(1.0, 16000.0 / max(rect.width(), 1.0), 16000.0 / max(rect.height(), 1.0))
    image_size = QSize(
        max(1, round(rect.width() * scale)),
        max(1, round(rect.height() * scale)),
    )
    image = QImage(image_size, QImage.Format_ARGB32)
    image.fill(QColor(CANVAS_BACKGROUND))
    painter = QPainter(image)
    scene.render(painter, target=QRectF(image.rect()), source=rect)
    painter.end()
    image.save(str(path))


def export_scene_svg(scene: QGraphicsScene, path: str | Path) -> None:
    rect = _export_rect(scene)
    target = QRectF(0, 0, rect.width(), rect.height())
    generator = QSvgGenerator()
    generator.setFileName(str(path))
    generator.setSize(rect.size().toSize())
    generator.setViewBox(target)
    generator.setTitle(f"{APP_NAME} topology")
    generator.setDescription("Exported network topology")
    painter = QPainter(generator)
    painter.fillRect(target, QColor(CANVAS_BACKGROUND))
    scene.render(painter, target=target, source=rect)
    painter.end()


def _visible_scene_rect(scene: QGraphicsScene) -> QRectF:
    visible_rect = getattr(scene, "visible_items_bounding_rect", None)
    if callable(visible_rect):
        return visible_rect()
    bounds = QRectF()
    for item in scene.items():
        if not item.isVisibleTo(None):
            continue
        item_rect = item.sceneBoundingRect()
        bounds = item_rect if bounds.isNull() else bounds.united(item_rect)
    return bounds


def _export_rect(scene: QGraphicsScene) -> QRectF:
    bounds = _visible_scene_rect(scene)
    if bounds.isEmpty():
        return QRectF(0, 0, 1200, 800)
    return bounds.adjusted(-80, -80, 80, 80)


def export_topology_xlsx(topology: Topology, path: str | Path) -> None:
    workbook = _xlsx_workbook([
        (
            tr("Topologie"),
            [
                [tr("Nom"), "MAC", tr("Modèle"), "IP"],
                *[
                    [
                        node.name,
                        _node_mac(node),
                        node.model,
                        node_ip_text(node),
                    ]
                    for node in topology.nodes
                    if _node_device_class(node) == "network"
                ],
            ],
        ),
        (
            tr("Équipements terminaux"),
            [
                [
                    "IP",
                    "MAC",
                    "OUI",
                    tr("Nom"),
                    tr("Nom du switch"),
                    tr("IP du switch"),
                    tr("Port de raccordement"),
                    tr("Capacité de la liaison"),
                ],
                *_terminal_rows(topology),
            ],
        ),
    ])
    target = Path(path)
    if target.suffix.lower() != ".xlsx":
        target = target.with_suffix(".xlsx")
    with ZipFile(target, "w", ZIP_DEFLATED) as archive:
        for name, content in workbook.items():
            archive.writestr(name, content)


def _terminal_rows(topology: Topology) -> list[list[str]]:
    rows: list[list[str]] = []
    linked_terminals: set[str] = set()
    nodes_by_id = {node.id: node for node in topology.nodes}
    for link in topology.links:
        source = nodes_by_id.get(link.source)
        target = nodes_by_id.get(link.target)
        if not source or not target:
            continue
        if _node_device_class(source) == "network" and _node_device_class(target) == "terminal":
            rows.append(_terminal_row(target, source, link, link.source_port))
            linked_terminals.add(target.id)
        elif _node_device_class(target) == "network" and _node_device_class(source) == "terminal":
            rows.append(_terminal_row(source, target, link, link.target_port))
            linked_terminals.add(source.id)
    for node in topology.nodes:
        if node.id not in linked_terminals and _node_device_class(node) == "terminal":
            rows.append(_terminal_row(node, None, None, ""))
    return rows


def _terminal_row(node: Node, switch: Node | None, link: Link | None, switch_port: str) -> list[str]:
    mac = _node_mac(node)
    oui = _node_oui(node, mac)
    return [
        node_ip_text(node),
        mac,
        oui,
        node.name,
        switch.name if switch else "",
        switch.ip if switch else "",
        switch_port,
        link.speed if link else "",
    ]


def _node_mac(node: Node) -> str:
    candidates = [
        str(node.metadata.get("mac_address", "")),
        str(node.metadata.get("remote_port", "")),
        str(node.metadata.get("lldp_remote_port", "")),
        str(node.metadata.get("lldp_placeholder_key", "")),
        node.name,
    ]
    for value in candidates:
        mac = normalize_mac(value)
        if mac and len(mac) == 17:
            return mac
    return ""


def _node_oui(node: Node, mac: str) -> str:
    oui = str(node.metadata.get("oui_vendor", ""))
    if (not oui or oui == "OUI inconnu") and mac:
        oui = vendor_for_mac(mac)
    return "" if oui == "OUI inconnu" else oui


def _node_device_class(node: Node) -> str:
    value = str(node.metadata.get("device_class", "")).lower()
    if value in {"network", "terminal"}:
        return value
    if node.role in {"access", "distribution", "core", "router", "firewall"}:
        return "network"
    if node.role in {"endpoint", "server"}:
        return "terminal"
    return "unknown"


def _xlsx_workbook(sheets: list[tuple[str, list[list[str]]]]) -> dict[str, str]:
    files = {
        "[Content_Types].xml": _content_types(len(sheets)),
        "_rels/.rels": _root_rels(),
        "xl/workbook.xml": _workbook_xml(sheets),
        "xl/_rels/workbook.xml.rels": _workbook_rels(len(sheets)),
        "xl/styles.xml": _styles_xml(),
    }
    for index, (_name, rows) in enumerate(sheets, start=1):
        files[f"xl/worksheets/sheet{index}.xml"] = _sheet_xml(rows)
    return files


def _sheet_xml(rows: list[list[str]]) -> str:
    row_xml = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row, start=1):
            cell_ref = f"{_column_name(column_index)}{row_index}"
            style = ' s="1"' if row_index == 1 else ""
            cells.append(
                f'<c r="{cell_ref}" t="inlineStr"{style}><is><t>{escape(str(value or ""))}</t></is></c>'
            )
        row_xml.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    column_count = max((len(row) for row in rows), default=1)
    dimension = f"A1:{_column_name(column_count)}{max(len(rows), 1)}"
    columns = "".join(f'<col min="{index}" max="{index}" width="24" customWidth="1"/>' for index in range(1, column_count + 1))
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<dimension ref="{dimension}"/><sheetViews><sheetView workbookViewId="0"/></sheetViews>'
        f'<cols>{columns}</cols><sheetData>{"".join(row_xml)}</sheetData>'
        '<autoFilter ref="' + dimension + '"/>'
        '</worksheet>'
    )


def _content_types(sheet_count: int) -> str:
    sheets = "".join(
        f'<Override PartName="/xl/worksheets/sheet{index}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for index in range(1, sheet_count + 1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        f'{sheets}</Types>'
    )


def _root_rels() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )


def _workbook_xml(sheets: list[tuple[str, list[list[str]]]]) -> str:
    sheet_xml = "".join(
        f'<sheet name="{escape(_sheet_name(name))}" sheetId="{index}" r:id="rId{index}"/>'
        for index, (name, _rows) in enumerate(sheets, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{sheet_xml}</sheets></workbook>'
    )


def _workbook_rels(sheet_count: int) -> str:
    sheet_rels = "".join(
        f'<Relationship Id="rId{index}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{index}.xml"/>'
        for index in range(1, sheet_count + 1)
    )
    styles_id = sheet_count + 1
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'{sheet_rels}<Relationship Id="rId{styles_id}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'
    )


def _styles_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0"/></cellXfs>'
        '</styleSheet>'
    )


def _column_name(index: int) -> str:
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _sheet_name(value: str) -> str:
    cleaned = "".join("_" if char in r'[]:*?/\\' else char for char in value)
    return cleaned[:31] or tr("Feuille")
