import hashlib
from pathlib import Path
import stat
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

from deploy.prepare_maven_scan_cache import prepared_poms, regular, require_exact_cache

KEY = "maven-Linux-X64-" + "a" * 64
POM = (b'<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>'
       b'<groupId>org.example</groupId><artifactId>example</artifactId><version>1.0</version></project>')


class MavenScanCacheTest(unittest.TestCase):
    def test_exact_cache_identity_required(self):
        require_exact_cache("true", KEY, KEY, KEY)
        for values in (("false", KEY, KEY, KEY), ("", KEY, KEY, KEY),
                       ("true", KEY, KEY+"fallback", KEY),
                       ("true", KEY+"fallback", KEY, KEY),
                       ("true", "other", "other", "other")):
            with self.subTest(values=values), self.assertRaises(ValueError):
                require_exact_cache(*values)

    def fixture(self, root, content=POM, checksum=True):
        cache = root / "cache"
        version = cache / "org" / "example" / "example" / "1.0"
        version.mkdir(parents=True)
        pom = version / "example-1.0.pom"
        pom.write_bytes(content)
        if checksum:
            pom.with_suffix(".pom.sha1").write_text(hashlib.sha1(content).hexdigest(), encoding="ascii")
        return cache, pom

    def test_two_fresh_homes_only_copy_verified_poms(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache, pom = self.fixture(root)
            pom.with_suffix(".jar").write_bytes(b"synthetic not copied")
            pom.with_name("_remote.repositories").write_text("synthetic", encoding="ascii")
            pre, final = root / "pre", root / "final"
            first = prepared_poms(cache, pre)
            self.assertEqual(first, prepared_poms(cache, final))
            for home in (pre, final):
                files = [p for p in home.rglob("*") if p.is_file()]
                self.assertEqual(files, [home / ".m2" / "repository" / pom.relative_to(cache)])
                self.assertEqual(files[0].read_bytes(), POM)
            with self.assertRaises(ValueError):
                prepared_poms(cache, pre)
            self.assertEqual(pom.read_bytes(), POM)

    def test_reject_missing_empty_or_unverified_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(OSError):
                prepared_poms(root / "missing", root / "missing-home")
            cache = root / "empty"
            cache.mkdir()
            with self.assertRaises(ValueError):
                prepared_poms(cache, root / "empty-home")
            cache, pom = self.fixture(root, checksum=False)
            with self.assertRaises(ValueError):
                prepared_poms(cache, root / "home")
            self.assertFalse((root / "home").exists())
            pom.with_suffix(".pom.sha1").write_text("0" * 40, encoding="ascii")
            with self.assertRaises(ValueError):
                prepared_poms(cache, root / "home")
            self.assertFalse((root / "home").exists())

    def test_reject_unknown_files_or_noncanonical_pom_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache, pom = self.fixture(root)
            extra = pom.with_name("settings.xml")
            extra.write_bytes(b"<settings/>")
            with self.assertRaises(ValueError):
                prepared_poms(cache, root / "home")
            extra.unlink()
            pom.rename(pom.with_name("wrong.pom"))
            with self.assertRaises(ValueError):
                prepared_poms(cache, root / "home")
            self.assertFalse((root / "home").exists())

    def test_reject_abnormal_pom_content_or_limits(self):
        for content in (b"<settings/>", b"<!DOCTYPE project><project/>", b"<not-closed"):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                cache, _ = self.fixture(root, content)
                with self.assertRaises((ValueError, ET.ParseError)):
                    prepared_poms(cache, root / "home")
                self.assertFalse((root / "home").exists())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache, _ = self.fixture(root)
            for limit in ("MAX_POM_BYTES", "MAX_TOTAL_BYTES", "MAX_ENTRIES", "MAX_POMS"):
                with self.subTest(limit=limit), patch("deploy.prepare_maven_scan_cache." + limit, 0):
                    with self.assertRaises(ValueError):
                        prepared_poms(cache, root / "home")

    def test_inherited_coordinates_and_explicit_local_properties(self):
        inherited = (b'<project><parent><groupId>org.example</groupId><artifactId>parent</artifactId>'
                     b'<version>1.0</version></parent><artifactId>example</artifactId></project>')
        explicit = (b'<project><groupId>org.example</groupId><artifactId>example</artifactId>'
                    b'<version>${revision}${changelist}</version><properties>'
                    b'<revision>1.0</revision><changelist></changelist></properties></project>')
        for content in (inherited, explicit):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                cache, _ = self.fixture(root, content)
                self.assertEqual(len(prepared_poms(cache, root / "home")), 64)

    def test_reject_wellformed_wrong_coordinates_and_unknown_expressions(self):
        variants = (
            POM.replace(b"<groupId>org.example</groupId>", b"<groupId>org.other</groupId>"),
            POM.replace(b"<artifactId>example</artifactId>", b"<artifactId>other</artifactId>"),
            POM.replace(b"<version>1.0</version>", b"<version>2.0</version>"),
            POM.replace(b"<version>1.0</version>", b"<version>${unknown}</version>"),
            POM.replace(b"<version>1.0</version>", b"<version>1.0</version><version>1.0</version>"),
        )
        for content in variants:
            with self.subTest(content=content), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                cache, _ = self.fixture(root, content)
                with self.assertRaises(ValueError):
                    prepared_poms(cache, root / "home")
                self.assertFalse((root / "home").exists())

    def test_valid_pom_change_cannot_match_preflight_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache, pom = self.fixture(root)
            before = prepared_poms(cache, root / "pre")
            changed = POM.replace(b"</project>", b"<description>updated fixture</description></project>")
            pom.write_bytes(changed)
            pom.with_suffix(".pom.sha1").write_text(hashlib.sha1(changed).hexdigest(), encoding="ascii")
            after = prepared_poms(cache, root / "final")
            self.assertNotEqual(before, after)

    def test_reject_reparse_symlink_and_special_files(self):
        for mode, attr, links in ((stat.S_IFLNK, 0, 1), (stat.S_IFREG, 0x400, 1),
                                  (stat.S_IFREG, 0, 2), (stat.S_IFIFO, 0, 1)):
            with self.subTest(mode=mode, attr=attr, links=links):
                path = Mock()
                path.lstat.return_value = Mock(st_mode=mode, st_file_attributes=attr, st_nlink=links)
                with self.assertRaises(ValueError):
                    regular(path)


if __name__ == "__main__":
    unittest.main()
