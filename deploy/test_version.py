"""Lightweight release version consistency checks; no builds or network."""

from pathlib import Path
import unittest

from deploy.check_version import repository_version, verify_versions

VERSION = "2.3.4"
POM = '<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><version>9.9.9</version></parent><version>2.3.4</version></project>'
PACKAGE = {"version": VERSION}
LOCK = {"version": VERSION, "packages": {"": {"version": VERSION}}}


class VersionTest(unittest.TestCase):
    def test_current_checkout(self):
        self.assertRegex(repository_version(Path(__file__).resolve().parents[1]), r"^v[0-9]+\.[0-9]+\.[0-9]+$")

    def test_source_test_and_initialization_use_exact_jar_version(self):
        root = Path(__file__).resolve().parents[1]
        script = (root / "db/test.sh").read_text(encoding="utf-8")
        self.assertIn("version=$(cat ../VERSION)", script)
        self.assertIn('api_jar="target/api-$version.jar"', script)
        self.assertEqual(script.count('--entrypoint java "$image" -jar "$api_jar"'), 2)
        self.assertNotIn("0.1.0-SNAPSHOT.jar", script)
        reference = (root / "docs/reference.md").read_text(encoding="utf-8")
        self.assertIn('java -jar "api/target/api-$(cat VERSION).jar" --init-platform', reference)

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
