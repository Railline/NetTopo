from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lantopo.diagnostics import log_exception


class DiagnosticsTests(unittest.TestCase):
    def test_exception_is_written_to_the_local_log(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log_path = Path(directory) / "nettopo.log"
            with patch("lantopo.diagnostics.LOG_PATH", log_path):
                try:
                    raise ValueError("synthetic failure")
                except ValueError as exception:
                    returned_path = log_exception("test context", exception)

            content = log_path.read_text(encoding="utf-8")

        self.assertEqual(returned_path, log_path)
        self.assertIn("test context", content)
        self.assertIn("ValueError: synthetic failure", content)


if __name__ == "__main__":
    unittest.main()
