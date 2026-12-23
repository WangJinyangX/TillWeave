"""Validate the wheel provenance index against the current lock."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class WheelSourcesTest(unittest.TestCase):
    def test_requirements_and_platform(self):
        data = json.loads((ROOT / "licenses/worker-wheel-sources.json").read_text(encoding="utf-8"))
        package = data["package"]
        requirements = (ROOT / "worker/requirements.txt").read_text(encoding="utf-8")
        entry = re.search(r"^psycopg-binary==([^\s]+)[^\n]*(?:\n[ \t]+--hash=sha256:[a-f0-9]{64}(?: \\)?)*", requirements, re.M)
        self.assertIsNotNone(entry)
        self.assertEqual(package["version"], entry.group(1))
        self.assertIn("--hash=sha256:" + package["sha256"], entry.group())
        self.assertEqual(package["wheel"], f"psycopg_binary-{package['version']}-cp313-cp313-musllinux_1_2_x86_64.whl")

    def test_recipe_material_scope(self):
        data = json.loads((ROOT / "licenses/worker-wheel-sources.json").read_text(encoding="utf-8"))
        owners = {"libcom_err": "e2fsprogs", "libcrypto3": "openssl", "libssl3": "openssl",
                  "krb5-libs": "krb5", "keyutils-libs": "keyutils", "libldap": "openldap",
                  "libsasl": "cyrus-sasl"}
        recipes = {r["origin"]: r for r in data["recipes"]}
        self.assertEqual(len(recipes), len(data["recipes"]))
        self.assertEqual(set(recipes), set(owners.values()))
        self.assertEqual(set(owners), set(data["bundledOwnerVersions"]))
        for owner, origin in owners.items():
            self.assertEqual(data["bundledOwnerVersions"][owner], recipes[origin]["version"])
        counts = {"official-small-material-sha512-verified": 0, "recipe-sha512-declared-not-downloaded": 0}
        for recipe in recipes.values():
            self.assertRegex(recipe["recipeCommit"], r"^[a-f0-9]{40}$")
            self.assertTrue(recipe["license"])
            prefix = f"https://raw.githubusercontent.com/alpinelinux/aports/{recipe['recipeCommit']}/main/{recipe['origin']}/"
            self.assertEqual(recipe["recipeUrl"], prefix + "APKBUILD")
            self.assertEqual(len({m["name"] for m in recipe["materials"]}), len(recipe["materials"]))
            for material in recipe["materials"]:
                self.assertRegex(material["sha512"], r"^[a-f0-9]{128}$")
                counts[material["verification"]] += 1
                self.assertTrue(material["url"].startswith("https://"))
                if material["verification"] == "official-small-material-sha512-verified":
                    self.assertEqual(material["url"], prefix + material["name"])
        self.assertEqual(counts, {"official-small-material-sha512-verified": 21, "recipe-sha512-declared-not-downloaded": 6})
        self.assertIn("not a complete redistribution package", data["scope"])
        self.assertNotEqual(data["libpq"]["configureOpenSSL"], data["bundledOwnerVersions"]["libcrypto3"].split("-r")[0])
