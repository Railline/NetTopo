from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: clean_topology_links.py <topology.json> [link-id...]")
        return 2
    path = Path(sys.argv[1])
    remove_ids = set(sys.argv[2:])
    if not remove_ids:
        print("Aucun lien a supprimer.")
        return 0

    data = json.loads(path.read_text(encoding="utf-8"))
    links = data.get("links", [])
    before = len(links)
    kept = [link for link in links if str(link.get("id", "")) not in remove_ids]
    removed = before - len(kept)
    if removed != len(remove_ids):
        existing = {str(link.get("id", "")) for link in links}
        missing = sorted(remove_ids - existing)
        print(f"Attention: lien(s) introuvable(s): {', '.join(missing)}")
    if removed == 0:
        print("Aucun lien supprime.")
        return 0

    backup = path.with_suffix(path.suffix + ".bak")
    shutil.copy2(path, backup)
    data["links"] = kept
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Sauvegarde: {backup}")
    print(f"Liens supprimes: {removed}")
    for link_id in sorted(remove_ids):
        print(f"- {link_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
