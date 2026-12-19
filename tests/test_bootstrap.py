from __future__ import annotations

import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import bootstrap_native  # noqa: E402


class ZipExtractionTests(unittest.TestCase):
    def test_extract_zip_preserves_executable_mode(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "plugin.zip"
            info = zipfile.ZipInfo("plugin/bin/tool")
            info.external_attr = 0o100755 << 16
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr(info, "#!/bin/sh\nexit 0\n")
            destination = root / "out"
            bootstrap_native.extract_zip(archive, destination)
            binary = destination / "plugin/bin/tool"
            self.assertTrue(binary.exists())
            self.assertTrue(binary.stat().st_mode & 0o111)
            self.assertEqual(binary.stat().st_mode & 0o777, 0o755)
            self.assertTrue(os.access(binary, os.X_OK))

    def test_extract_zip_rejects_parent_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "bad.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("../escape.txt", "no")
            with self.assertRaises(RuntimeError):
                bootstrap_native.extract_zip(archive, root / "out")


if __name__ == "__main__":
    unittest.main()
