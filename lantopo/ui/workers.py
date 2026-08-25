from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from threading import Event, Lock

from PySide6.QtCore import QObject, Signal

from lantopo.arp_discovery import discover_ip_mac
from lantopo.i18n import tr
from lantopo.models import Node, Topology
from lantopo.monitoring import CounterSample, poll_link_counters, rates_from_samples
from lantopo.oui import IEEE_OUI_URL, update_local_oui_database
from lantopo.snmp_discovery import SnmpConfig, describe_snmp_error, discover


class DiscoveryWorker(QObject):
    finished = Signal(list, list)
    progress = Signal(int, int, str)

    def __init__(self, config: SnmpConfig | list[SnmpConfig]) -> None:
        super().__init__()
        self.configs = config if isinstance(config, list) else [config]
        self._cancelled = Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def run(self) -> None:
        nodes: list[Node] = []
        errors: list[str] = []
        configs = [replace(config) for config in self.configs if config.targets]
        total_targets = sum(len(config.targets) for config in configs)
        completed_targets = 0
        progress_lock = Lock()

        def target_completed(target: str) -> None:
            nonlocal completed_targets
            with progress_lock:
                completed_targets += 1
                self.progress.emit(completed_targets, total_targets, target)

        if not configs:
            self.finished.emit([], [])
            return

        profile_workers = min(len(configs), 4)
        total_concurrency = max(max(1, int(config.max_concurrency)) for config in configs)
        per_profile_concurrency = max(1, total_concurrency // profile_workers)
        for config in configs:
            config.max_concurrency = min(max(1, int(config.max_concurrency)), per_profile_concurrency)

        if len(configs) == 1:
            discovery_results = [_safe_discover(configs[0], target_completed, self._cancelled.is_set)]
        else:
            with ThreadPoolExecutor(max_workers=profile_workers) as executor:
                futures = [
                    executor.submit(_safe_discover, config, target_completed, self._cancelled.is_set)
                    for config in configs
                ]
                discovery_results = [future.result() for future in futures]
        for discovered, config_errors in discovery_results:
            nodes.extend(discovered)
            errors.extend(config_errors)
        self.finished.emit(nodes, errors)


class MonitoringWorker(QObject):
    finished = Signal(dict, dict, list)

    def __init__(
        self,
        config: SnmpConfig | list[SnmpConfig],
        topology: Topology,
        previous: dict[str, CounterSample],
    ) -> None:
        super().__init__()
        self.config = config
        self.topology = deepcopy(topology)
        self.previous = dict(previous)
        self._cancelled = Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def run(self) -> None:
        try:
            counters, errors, failed_links = poll_link_counters(
                self.config,
                self.topology,
                cancelled=self._cancelled.is_set,
            )
            rates, samples, offline = rates_from_samples(self.previous, counters)
        except Exception as exc:
            self.finished.emit(
                {},
                {"samples": {}, "offline": set()},
                [tr("Monitoring interrompu : {error}", error=exc)],
            )
            return
        self.finished.emit(
            rates,
            {"samples": samples, "offline": offline, "unknown": failed_links},
            errors,
        )


class OuiUpdateWorker(QObject):
    finished = Signal(int, str, str)

    def __init__(self, url: str = IEEE_OUI_URL) -> None:
        super().__init__()
        self.url = url
        self._cancelled = Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def run(self) -> None:
        try:
            count, path = update_local_oui_database(self.url, cancelled=self._cancelled.is_set)
        except Exception as exc:
            self.finished.emit(0, "", str(exc))
            return
        self.finished.emit(count, str(path), "")


class ArpScanWorker(QObject):
    finished = Signal(dict, dict, list, object)
    progress = Signal(str, int, int)

    def __init__(
        self,
        networks: list[str],
        timeout_ms: int = 250,
        max_workers: int = 64,
        target_macs: set[str] | None = None,
    ) -> None:
        super().__init__()
        self.networks = networks
        self.timeout_ms = timeout_ms
        self.max_workers = max_workers
        self.target_macs = target_macs
        self._cancelled = Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def run(self) -> None:
        try:
            table, hostnames, errors, stats = discover_ip_mac(
                self.networks,
                self.timeout_ms,
                self.max_workers,
                cancelled=self._cancelled.is_set,
                target_macs=self.target_macs,
                progress_callback=self.progress.emit,
            )
        except Exception as exc:
            self.finished.emit(
                {},
                {},
                [tr("Recherche IP interrompue : {error}", error=exc)],
                None,
            )
            return
        self.finished.emit(table, hostnames, errors, stats)


def _safe_discover(
    config: SnmpConfig,
    progress_callback=None,
    cancelled=None,
) -> tuple[list[Node], list[str]]:
    try:
        return discover(
            config,
            progress_callback=progress_callback,
            cancelled=cancelled,
        )
    except Exception as exc:
        targets = ", ".join(config.targets[:3]) or tr("profil sans cible")
        return [], [
            tr(
                "Découverte interrompue ({targets}) : {error}",
                targets=targets,
                error=describe_snmp_error(exc),
            )
        ]
