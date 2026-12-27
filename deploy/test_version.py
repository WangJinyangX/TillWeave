"""Lightweight release version consistency checks; no builds or network."""

from pathlib import Path
import unittest
import subprocess
import sys

from deploy.check_version import repository_version, verify_versions

VERSION = "2.3.4"
POM = '<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><version>9.9.9</version></parent><version>2.3.4</version></project>'
PACKAGE = {"version": VERSION}
LOCK = {"version": VERSION, "packages": {"": {"version": VERSION}}}


class VersionTest(unittest.TestCase):
    def test_current_checkout(self):
        self.assertRegex(repository_version(Path(__file__).resolve().parents[1]), r"^v[0-9]+\.[0-9]+\.[0-9]+$")

    def test_release_cli(self):
        root = Path(__file__).resolve().parents[1]
        version = "v" + (root / "VERSION").read_text().strip()
        for tag, expected in ((version, 0), (version + "-rc", 1)):
            result = subprocess.run([sys.executable, "deploy/check_version.py", tag],
                                    cwd=root, capture_output=True, text=True)
            self.assertEqual(result.returncode, expected)
            if not expected:
                self.assertEqual(result.stdout.strip(), tag)

    def test_consistent_versions(self):
        self.assertEqual(verify_versions(VERSION, POM, PACKAGE, LOCK, "v2.3.4"), "v2.3.4")

    def test_release_mismatch_rejected(self):
        for version, pom, package, lock, intended in (
            ("02.3.4", POM, PACKAGE, LOCK, None),
            (VERSION, POM.replace("2.3.4", "2.3.3"), PACKAGE, LOCK, None),
            (VERSION, POM, {}, LOCK, None),
            (VERSION, POM, PACKAGE, {"packages": {"": {"version": VERSION}}}, None),
            (VERSION, POM, PACKAGE, {"version": VERSION, "packages": {"": {}}}, None),
            (VERSION, POM, PACKAGE, LOCK, "v2.3.5"),
        ):
            with self.subTest(version=version, intended=intended), self.assertRaises(ValueError):
                verify_versions(version, pom, package, lock, intended)


if __name__ == "__main__":
    unittest.main()
