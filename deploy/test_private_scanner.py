import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from deploy.private_scanner import command, database_state, mount, parse_manifest, plain, verify_sbom

D = "sha256:" + "a" * 64
C = "sha256:" + "b" * 64
L = ["sha256:" + "c" * 64, "sha256:" + "d" * 64]
NOW = datetime(2026, 1, 1, 1, tzinfo=timezone.utc)
START, END = "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"


def receipt(root):
    data = {"schemaVersion": 1, "privateUseOnly": True, "reviewReceiptSha256": "a"*64,
            "runtime": {"root": D, "config": C, "orderedDiffIds": L,
                        "version": "0.77.0", "binarySha256": "b"*64}, "databases": {}}
    for role, version, name in (("db", 2, "trivy.db"), ("java-db", 1, "trivy-java.db")):
        directory = root / role
        directory.mkdir()
        files = {"metadata.json": json.dumps({"Version": version, "UpdatedAt": START,
                                              "NextUpdate": END}).encode(), name: b"synthetic bytes"}
        for f, raw in files.items():
            (directory / f).write_bytes(raw)
        data["databases"][role] = {"schema": version, "updatedAt": START, "nextUpdate": END,
                                    "officialManifestSha256": "c"*64, "officialLayerSha256": "d"*64,
                                    "files": {f: {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}
                                              for f,b in files.items()}}
    return data


class PrivateScannerContract(unittest.TestCase):
    def test_db_identity_both_roles_and_time(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            spec = receipt(root)
            parsed = parse_manifest(json.dumps(spec))
            self.assertEqual(set(database_state(root, parsed["databases"], now=NOW)), {"db", "java-db"})
            for bad_time in (datetime(2025,12,31,tzinfo=timezone.utc), datetime(2026,1,2,tzinfo=timezone.utc)):
                with self.assertRaises(ValueError):
                    database_state(root, spec["databases"], now=bad_time)
            (root/"java-db"/"trivy-java.db").write_bytes(b"synthetic byteS")
            with self.assertRaises(ValueError):
                database_state(root, spec["databases"], now=NOW)

    def test_manifest_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            original = receipt(Path(d))
            for mutation in (
                lambda x: x.update(privateUseOnly=False),
                lambda x: x["runtime"].update(root="latest"),
                lambda x: x["runtime"].update(orderedDiffIds=[]),
                lambda x: x["databases"].pop("java-db"),
                lambda x: x["databases"]["db"].update(schema=1),
                lambda x: x["databases"]["db"]["files"].pop("metadata.json")):
                data = copy.deepcopy(original)
                mutation(data)
                with self.assertRaises(ValueError):
                    parse_manifest(json.dumps(data))

    def test_only_immutable_nonroot_offline_exact_mounts(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cache, source = root/"cache", root/"source"
            cache.mkdir(); source.mkdir()
            cmd = command(D, cache, "2"*32, mount(source, "/input", readonly=True))
            self.assertEqual(cmd[-3:], [D, "--cache-dir", "/trivy-cache"])
            for pair in (("--pull", "never"), ("--network", "none"),
                         ("--user", "10001:10001"), ("--cap-drop", "ALL")):
                i = cmd.index(pair[0]); self.assertEqual(cmd[i:i+2], list(pair))
            self.assertIn("--read-only", cmd)
            self.assertNotIn("--privileged", cmd)
            self.assertIn("type=bind,source="+str(source)+",target=/input,readonly", cmd)
            self.assertTrue(all("docker.sock" not in x for x in cmd))
            with self.assertRaises(ValueError): command("latest", cache, "2"*32)
            with self.assertRaises(ValueError): mount(root/"a,b", "/input")
            with self.assertRaises(ValueError): plain(cache, source, directory=True)

    def test_selected_image_and_same_raw_inventory(self):
        proof = {"config": C, "orderedDiffIds": L}
        raw = {"Metadata": {"ImageID": C, "DiffIDs": L,
                           "OS": {"Family": "alpine", "Name": "3.25"}},
               "Results": [{"Class": "os-pkgs","Packages": [{"Name":"test","Version":"1"}]},
                           {"Class": "lang-pkgs","Packages": [{"Name":"jar","Version":"2"}]}]}
        cdx = {"metadata": {"component": {"properties": [
            {"name":"aquasecurity:trivy:ImageID","value":C},
            *({"name":"aquasecurity:trivy:DiffID","value":x} for x in L)]}},
            "components": [{"name":"test","version":"1"}, {"name":"jar","version":"2"}]}
        verify_sbom(raw, cdx, proof)
        for mutation in (lambda x: x["components"].pop(),
                         lambda x: x["metadata"]["component"]["properties"].pop(),
                         lambda x: x["metadata"]["component"]["properties"][0].update(value=D)):
            bad = copy.deepcopy(cdx); mutation(bad)
            with self.assertRaises(ValueError):
                verify_sbom(raw, bad, proof)
        switch = copy.deepcopy(raw); switch["Metadata"]["DiffIDs"] = list(reversed(L))
        with self.assertRaises(ValueError): verify_sbom(switch, cdx, proof)

    def test_scan_builds_exact_offline_command_and_retains_raw(self):
        from unittest.mock import patch
        from deploy.private_scanner import Scanner
        with tempfile.TemporaryDirectory() as d:
            out=Path(d); source=out/"source"; source.mkdir(); cache=out/"cache"; cache.mkdir()
            obj=Scanner.__new__(Scanner); obj.out=out;obj.cache=cache;obj.label="2"*32;obj.runtime={"root":D}
            path=out/"raw.json"
            observed=[]
            def fake(args):
                observed.append(args)
                selected=[x for x in args if x.startswith("type=bind,source=") and x.endswith(",target=/reports")]
                self.assertEqual(len(selected),1)
                folder=Path(selected[0].removeprefix("type=bind,source=").removesuffix(",target=/reports"))
                (folder/"original.json").write_text('{"ArtifactName":"/input"}',encoding="utf-8")
                return 1, None
            with patch("deploy.private_scanner.inspect.run_scanner",side_effect=fake):
                raw, code, target = obj._scan(source,path,source_scan=True)
            self.assertEqual((raw["ArtifactName"],code,target),("/input",1,"/input"))
            self.assertTrue(path.is_file())
            self.assertEqual(observed[0][-1],"/input")
            for flag in ("--offline-scan","--skip-db-update","--skip-java-db-update","--include-non-failures",
                         "--list-all-pkgs","--exit-code"):
                self.assertIn(flag,observed[0])
            self.assertIn("UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL",observed[0])
            self.assertIn("vuln,secret,misconfig",observed[0])
            self.assertIn("/dev/null",observed[0])
            with self.assertRaises(ValueError): obj._scan(source,path,source_scan=True)


if __name__ == "__main__":
    unittest.main()
