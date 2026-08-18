from __future__ import annotations

import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INSTALL_PATH = ROOT / "install.py"
SPEC = importlib.util.spec_from_file_location("absurd_research_installer", INSTALL_PATH)
assert SPEC and SPEC.loader
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


class InstallerTestCase(unittest.TestCase):
    def test_package_has_one_skill_root_and_no_bytecode(self):
        with tempfile.TemporaryDirectory() as temp:
            package = Path(temp) / "skill.zip"
            result = installer.package_to(package, force=False, dry_run=False)
            self.assertEqual(result["package"], str(package.resolve()))
            with zipfile.ZipFile(package) as archive:
                names = archive.namelist()
            self.assertIn("absurd-research-lab/SKILL.md", names)
            self.assertTrue(all(name.startswith("absurd-research-lab/") for name in names))
            self.assertFalse(any("__pycache__" in name or name.endswith(".pyc") for name in names))

    def test_force_install_creates_recoverable_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "absurd-research-lab"
            destination.mkdir()
            marker = destination / "old.txt"
            marker.write_text("old", encoding="utf-8")
            result = installer.install_to(destination, force=True, dry_run=False)
            backup = Path(result["backup"])
            self.assertTrue((destination / "SKILL.md").is_file())
            self.assertEqual((backup / "old.txt").read_text(encoding="utf-8"), "old")

    def test_existing_destination_is_not_overwritten_by_default(self):
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "absurd-research-lab"
            destination.mkdir()
            with self.assertRaises(installer.InstallError):
                installer.install_to(destination, force=False, dry_run=False)

    def test_installer_refuses_source_ancestor_and_descendant_targets(self):
        with self.assertRaises(installer.InstallError):
            installer.install_to(ROOT, force=True, dry_run=True)
        with self.assertRaises(installer.InstallError):
            installer.install_to(installer.SOURCE_DIR / "nested", force=True, dry_run=True)
        with self.assertRaises(installer.InstallError):
            installer.package_to(installer.SOURCE_DIR / "nested.zip", force=True, dry_run=True)


if __name__ == "__main__":
    unittest.main()
