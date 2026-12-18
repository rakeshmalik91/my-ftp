"""Unit tests for packaging/release_tools.py: the MSI version mapping and
the WiX file harvest release.bat depends on. The batch script itself is
exercised by a real local build; what is pinned here is the pure logic."""
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "packaging"))
_spec = importlib.util.spec_from_file_location(
    "release_tools", os.path.join(REPO, "packaging", "release_tools.py"))
tools = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tools)

NS = "{http://schemas.microsoft.com/wix/2006/wi}"


class MsiVersionTests(unittest.TestCase):
    def test_the_year_is_rebased_into_the_byte_range(self):
        self.assertEqual(tools.msi_version("2026.12.13"), "26.12.13.0")
        self.assertEqual(tools.msi_version("2026.01.05"), "26.1.5.0")
        self.assertEqual(tools.msi_version("2000.01.01"), "0.1.1.0")

    def test_ordering_is_preserved(self):
        versions = [tools.msi_version(d) for d in
                    ("2025.12.31", "2026.01.01", "2026.12.13", "2027.01.01")]
        quads = [tuple(int(p) for p in v.split(".")) for v in versions]
        self.assertEqual(quads, sorted(quads))

    def test_bad_dates_are_rejected(self):
        for bad in ("2026-12-13", "26.12.13", "2026.13.01", "2026.12.32",
                    "1999.01.01", "", None, "release"):
            with self.assertRaises(ValueError, msg=str(bad)):
                tools.msi_version(bad)


class WixFragmentTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-wixfrag-")
        self.stage = os.path.join(self.root, "myftp")
        for rel in ("myftp-tray.exe", "myftp-server.exe",
                    os.path.join("_internal", "python312.dll"),
                    os.path.join("static", "header.js"),
                    os.path.join("static", "pdfjs", "pdf.min.mjs"),
                    os.path.join("lib", "exif-tools", "exiftool.exe")):
            path = os.path.join(self.stage, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(b"x")
        self.out = os.path.join(self.root, "gen", "files.wxs")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def doc(self):
        tools.wix_fragment(self.stage, self.out)
        with open(self.out, "r", encoding="utf-8") as f:
            return ET.parse(f)

    def test_every_file_becomes_a_component_in_its_directory(self):
        root = self.doc().getroot()
        components = root.iter(NS + "Component")
        files = [(el.get("Name"), el.get("Source"))
                 for el in root.iter(NS + "File")]
        self.assertEqual(len(files), 6)
        self.assertEqual(len(list(components)), 6)
        sources = [src for _name, src in files]
        for source in sources:
            self.assertTrue(source.startswith("$(var.StagingDir)\\"), source)
        self.assertIn("$(var.StagingDir)\\_internal\\python312.dll", sources)
        self.assertIn("$(var.StagingDir)\\static\\pdfjs\\pdf.min.mjs", sources)

    def test_ids_are_unique_and_the_tree_nests(self):
        root = self.doc().getroot()
        ids = [el.get("Id") for el in root.iter()
               if el.tag in (NS + "Directory", NS + "Component")]
        self.assertEqual(len(ids), len(set(ids)), "every id appears once")
        dirs = {el.get("Name") for el in root.iter(NS + "Directory")}
        self.assertEqual(dirs, {"_internal", "static", "pdfjs", "lib",
                                "exif-tools"})
        refs = [el.get("Id") for el in
                root.iter(NS + "ComponentRef")]
        self.assertEqual(len(refs), 6)

    def test_an_empty_staging_folder_is_an_error(self):
        empty = os.path.join(self.root, "empty")
        os.makedirs(empty)
        with self.assertRaises(ValueError):
            tools.wix_fragment(empty, self.out)


class StampVersionTests(unittest.TestCase):
    def test_it_writes_the_version(self):
        root = tempfile.mkdtemp(prefix="myftp-stamp-")
        try:
            path = tools.stamp_version(root, "2026.12.16")
            self.assertEqual(path, os.path.join(root, "VERSION"))
            with open(path, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "2026.12.16\n")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_it_refuses_an_empty_version(self):
        root = tempfile.mkdtemp(prefix="myftp-stamp-")
        try:
            with self.assertRaises(ValueError):
                tools.stamp_version(root, "  ")
        finally:
            shutil.rmtree(root, ignore_errors=True)


class SmokeGuardTests(unittest.TestCase):
    def test_a_missing_stage_fails_before_anything_runs(self):
        failures = tools.smoke(os.path.join(tempfile.gettempdir(),
                                            "myftp-no-such-stage"))
        self.assertEqual(len(failures), 2)
        self.assertTrue(all("missing" in f for f in failures))


class ProductAuthoringTests(unittest.TestCase):
    def test_the_upgrade_code_is_stable_and_the_version_is_a_variable(self):
        path = os.path.join(REPO, "packaging", "product.wxs")
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        self.assertIn('UpgradeCode="e028a0d0-a029-4cca-b906-e3ab27ac6f99"',
                      text)
        self.assertIn('Version="$(var.ProductVersion)"', text)
        self.assertIn('Id="APPLICATIONFOLDER"', text)
        ET.parse(path)  # must stay well-formed


if __name__ == "__main__":
    unittest.main(verbosity=2)
