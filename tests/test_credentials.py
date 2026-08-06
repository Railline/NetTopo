from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from lantopo.credentials import SECRET_MARKER, CredentialLoadReport
from lantopo.models import Topology
from lantopo.project_io import load_project, save_project


@unittest.skipUnless(os.name == "nt", "NetTopo uses Windows DPAPI")
class ProjectCredentialTests(unittest.TestCase):
    def test_project_secrets_are_encrypted_and_restored(self) -> None:
        secrets = {
            "community": "private-community-7b29",
            "auth_key": "auth-password-91c4",
            "privacy_key": "privacy-password-5e80",
        }
        topology = Topology.from_dict(
            {
                "name": "Protected",
                "metadata": {"snmp_settings": {"version": "v3", **secrets}},
                "nodes": [
                    {
                        "id": "switch-1",
                        "name": "Switch",
                        "metadata": {"snmp_profile": {"version": "v3", **secrets}},
                    }
                ],
                "links": [],
            }
        )

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "protected.json"
            save_project(path, topology)
            raw_text = path.read_text(encoding="utf-8")
            raw_payload = json.loads(raw_text)

            for secret in secrets.values():
                self.assertNotIn(secret, raw_text)
            self.assertEqual(
                raw_payload["metadata"]["snmp_settings"]["community"]["_nettopo_secret"],
                SECRET_MARKER,
            )

            loaded = load_project(path)

        self.assertEqual(loaded.metadata["snmp_settings"] | {}, {"version": "v3", **secrets})
        self.assertEqual(loaded.nodes[0].metadata["snmp_profile"], {"version": "v3", **secrets})
        self.assertEqual(getattr(loaded, "_credential_load_report"), CredentialLoadReport())

    def test_legacy_plaintext_project_is_migrated_on_save(self) -> None:
        legacy_secret = "legacy-community-f004"
        payload = {
            "name": "Legacy",
            "metadata": {"snmp_settings": {"community": legacy_secret}},
            "nodes": [],
            "links": [],
        }

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.json"
            path.write_text(json.dumps(payload), encoding="utf-8")

            loaded = load_project(path)
            report = getattr(loaded, "_credential_load_report")
            self.assertEqual(report.legacy_plaintext_fields, 1)
            self.assertEqual(loaded.metadata["snmp_settings"]["community"], legacy_secret)

            save_project(path, loaded)
            raw_text = path.read_text(encoding="utf-8")

        self.assertNotIn(legacy_secret, raw_text)
        self.assertIn(SECRET_MARKER, raw_text)

    def test_unavailable_dpapi_secret_is_cleared_without_blocking_load(self) -> None:
        payload = {
            "name": "Foreign credentials",
            "metadata": {
                "snmp_settings": {
                    "community": {
                        "_nettopo_secret": SECRET_MARKER,
                        "data": "bm90LWEtZHAtYXBpLWJsb2I=",
                    }
                }
            },
            "nodes": [],
            "links": [],
        }

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "foreign.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            loaded = load_project(path)

        self.assertEqual(loaded.metadata["snmp_settings"]["community"], "")
        report = getattr(loaded, "_credential_load_report")
        self.assertEqual(report.unavailable_fields, 1)


if __name__ == "__main__":
    unittest.main()
