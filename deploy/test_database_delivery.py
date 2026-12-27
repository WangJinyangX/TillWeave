"""Render the actual database/four-app delivery configurations without running services."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from tests.check_candidate import review_config

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40
NAMES = ("api", "web", "worker", "agent", "db")


class DatabaseDeliveryTest(unittest.TestCase):
    def compose(self, mode, overlays=()):
        env = {**os.environ, **{name: "fixture-only" for name in (
            "TW_DB_ADMIN", "TW_DB_MIGRATE", "TW_DB_API", "TW_DB_WORKER", "TW_AGENT_TOKEN")},
            "TW_MODEL_KEY_FILE": str(ROOT / "LICENSE"),
            "TW_DB_SOURCE_REVISION": SHA, "TW_DB_SOURCE_VERSION": "v1.1.0", "TW_DB_VERIFIED_REF": ""}
        args = ["docker", "compose", "-p", "tillweave-contract-only"]
        if mode == "standalone":
            args += ["--project-directory", str(ROOT / "deploy/compose"),
                     "-f", "deploy/compose/database.yaml", "-f", "tests/compose/compose.yml"]
        else:
            args += ["-f", "compose.yaml"]
            if mode in ("agent", "candidate-agent"):
                args += ["-f", "deploy/compose/agent.yaml"]
            if mode in ("candidate-agent", "fixture"):
                args += ["-f", "tests/compose/app.yml"]
        for overlay in overlays:
            args += ["-f", str(overlay)]
        result = subprocess.run(args + ["config", "--format", "json"], cwd=ROOT, env=env,
                                check=True, capture_output=True, text=True)
        return json.loads(result.stdout)

    def write_overlay(self, path, names, candidate):
        rows = ["services:"]
        for name in names:
            component = "db" if name == "migrate" else name
            image = (f"tillweave-inspection-{component}:sha-{SHA}" if candidate else
                     f"ghcr.io/wangjinyangx/tillweave-{component}@sha256:{'b'*64}")
            rows += [f"  {name}:", f"    image: {image}", "    build: !reset null"]
            if candidate:
                rows += ["    pull_policy: never"]
        path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    def test_single_database_recipe_is_shared_by_source_and_probe(self):
        for mode in ("base", "agent", "standalone"):
            with self.subTest(mode=mode):
                config = self.compose(mode)
                services = config["services"]
                if mode == "standalone":
                    self.assertEqual(config["volumes"]["pgdata"],
                                     {"name": "tillweave-contract-only_pgdata", "external": True})
                    for service in ("migrate", "probe"):
                        self.assertIn("/var/lib/postgresql", services[service]["tmpfs"])
                database = services["db"]
                self.assertEqual(Path(database["build"]["context"]).resolve(), ROOT / "deploy/docker/postgres")
                self.assertEqual(database["build"]["dockerfile"], "Dockerfile")
                self.assertEqual(database["build"]["labels"]["org.opencontainers.image.revision"], SHA)
                self.assertEqual(database["build"]["labels"]["org.opencontainers.image.version"], "v1.1.0")
                self.assertEqual(database["pull_policy"], "never")
                for name in (("migrate", "probe") if mode == "standalone" else ("migrate",)):
                    self.assertEqual(services[name]["image"], database["image"])
                    self.assertEqual(services[name]["pull_policy"], "never")
                    self.assertIsNone(services[name].get("build"))

    def test_exact_candidate_overlay_disables_build_and_keeps_other_config(self):
        with tempfile.TemporaryDirectory() as directory:
            overlay = Path(directory) / "candidate.yaml"
            for mode in ("base", "candidate-agent", "fixture"):
                baseline = self.compose(mode)
                if mode in ("candidate-agent", "fixture"):
                    self.assertFalse(baseline.get("volumes"))
                    for service in ("db", "migrate"):
                        mounts = baseline["services"][service]
                        self.assertTrue(any(path.split(":")[0] == "/var/lib/postgresql"
                                            for path in mounts["tmpfs"]))
                        self.assertTrue(all(v["type"] == "bind" for v in mounts["volumes"]))
                names = list(baseline["services"])
                self.write_overlay(overlay, names, candidate=True)
                actual = self.compose(mode, [overlay])
                identities = {name: {"ref": f"tillweave-inspection-{name}:sha-{SHA}",
                                     "id": "sha256:" + "e"*64} for name in NAMES}
                self.assertEqual(review_config(actual, identities, baseline, include_agent=mode == "candidate-agent")["migrate"], "db")

    def test_release_overlay_pulls_only_applications_and_preserves_local_db(self):
        with tempfile.TemporaryDirectory() as directory:
            overlay = Path(directory) / "release.yaml"
            for mode, expected_count in (("base", 3), ("agent", 4)):
                baseline = self.compose(mode)
                names = [name for name in baseline["services"] if name not in ("db", "migrate")]
                self.assertEqual(len(names), expected_count)
                self.write_overlay(overlay, names, candidate=False)
                services = self.compose(mode, [overlay])["services"]
                for name in ("db", "migrate"):
                    self.assertEqual(services[name], baseline["services"][name])
                for name in names:
                    self.assertTrue(services[name]["image"].startswith(f"ghcr.io/wangjinyangx/tillweave-{name}@sha256:"))
                    self.assertIsNone(services[name].get("build"))


if __name__ == "__main__":
    unittest.main()
