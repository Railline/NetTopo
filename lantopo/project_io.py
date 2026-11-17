from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from lantopo.credentials import (
    protect_project_payload,
    unprotect_project_payload,
)
from lantopo.models import Topology


def load_project(path: str | Path) -> Topology:
    with Path(path).open("r", encoding="utf-8") as handle:
        payload, credential_report = unprotect_project_payload(json.load(handle))
    topology = Topology.from_dict(payload)
    _clear_transient_monitoring_state(topology)
    topology._credential_load_report = credential_report
    return topology


def save_project(path: str | Path, topology: Topology) -> None:
    payload = topology.to_dict()
    _clear_transient_monitoring_payload(payload)
    _write_project_payload(Path(path), protect_project_payload(payload))


def save_project_unencrypted(path: str | Path, topology: Topology) -> None:
    payload = topology.to_dict()
    _clear_transient_monitoring_payload(payload)
    _write_project_payload(Path(path), payload)


def _write_project_payload(target: Path, payload: dict[str, object]) -> None:
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, target)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _clear_transient_monitoring_state(topology: Topology) -> None:
    for link in topology.links:
        for key in ("traffic", "offline", "monitor_state"):
            link.metadata.pop(key, None)


def _clear_transient_monitoring_payload(payload: dict[str, object]) -> None:
    links = payload.get("links", [])
    if not isinstance(links, list):
        return
    for link in links:
        if not isinstance(link, dict):
            continue
        metadata = link.get("metadata", {})
        if not isinstance(metadata, dict):
            continue
        for key in ("traffic", "offline", "monitor_state"):
            metadata.pop(key, None)
