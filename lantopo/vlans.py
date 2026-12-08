from __future__ import annotations

from dataclasses import dataclass

from lantopo.ports import port_key


VLAN_FDB = "1.3.6.1.2.1.17.7.1.4.2.1.3"
EGRESS = "1.3.6.1.2.1.17.7.1.4.2.1.4"
UNTAGGED = "1.3.6.1.2.1.17.7.1.4.2.1.5"
VLAN_NAME = "1.3.6.1.2.1.17.7.1.4.3.1.1"


def bridge_ports(bits):
    return {i * 8 + j + 1 for i, byte in enumerate(bytes.fromhex(bits))
            for j in range(8) if byte & (128 >> j)}


def vlan_inventory(names, databases, members, untagged, port_names):
    catalog, ports, fdb = {}, {}, {}
    for index in sorted(set(databases) | set(members) | set(names)):
        if not index or not 1 <= index[-1] <= 4094:
            continue
        vid = str(index[-1])
        catalog[vid] = names.get((index[-1],), "")
        if index in databases:
            fdb.setdefault(databases[index], set()).add(vid)
        if index not in members:
            continue
        bare = bridge_ports(untagged[index]) if index in untagged else None
        for port in bridge_ports(members[index]):
            key = port_key(port_names.get(str(port), str(port)))
            ports.setdefault(key, {})[vid] = ("member" if bare is None else
                                               "untagged" if port in bare else "tagged")
    return catalog, ports, {k: next(iter(v)) for k, v in fdb.items() if len(v) == 1}


@dataclass(frozen=True)
class Layers:
    mode: str = "speed"
    ports: bool = True
    traffic: bool = True
    trunks: bool = False
    vlan: str = ""
    accent: str = "#32c4cb"


def port_vlans(node, port):
    return node.metadata.get("vlan_ports", {}).get(port_key(port), {})


def observation_index(switch):
    rows = {}
    catalog = switch.metadata.get("vlan_catalog", {})
    if catalog:
        for r in switch.metadata.get("mac_table", []):
            vid = r.get("vlan")
            if vid in catalog and str(vid).isdigit():
                rows.setdefault((r["mac"].upper(), port_key(r["port"])), set()).add(vid)
    return rows
