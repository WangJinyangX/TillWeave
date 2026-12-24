import copy
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, mock_open, patch

from deploy.inspect_candidate import (FIELDS, fatal_category, inspect_fields, main, preflight_databases,
                                      scan, scan_diagnostic, scan_source, source_preflight, source_preflight_summary, summarize_report)

SHA = "a" * 40
DIGEST = "sha256:" + "b" * 64
LAYER = "sha256:" + "c" * 64
REF = "tillweave-inspection-api:sha-" + SHA
RAW = {"os": "linux", "architecture": "amd64", "id": DIGEST, "layers": [LAYER],
       "source": "https://github.com/WangJinyangX/TillWeave", "revision": SHA, "version": "v1.1.0"}
IMAGE = inspect_fields(RAW, REF, SHA, "v1.1.0")
SOURCE_CLEAR = {"status": "clear", "exitCode": 0,
                "findingCounts": {"Vulnerabilities": 0, "Secrets": 0, "Misconfigurations": 0}}
SOURCE_NONCLEAR = {"status": "findings", "exitCode": 1,
                   "findingCounts": {"Vulnerabilities": 1, "Secrets": 0, "Misconfigurations": 0}}
REPORT = {
    "SchemaVersion": 2, "ArtifactName": REF, "ArtifactType": "container_image",
    "Trivy": {"Version": "0.77.0"}, "Metadata": {"ImageID": DIGEST, "DiffIDs": [LAYER]},
    "Results": [{"Target": "private-free-form-target", "Class": "os-pkgs", "Type": "alpine", "Packages": [{"Name": "example"}]}],
}


class InspectionTest(unittest.TestCase):
    def test_exact_identity_and_database_has_identical_gate(self):
        self.assertEqual(IMAGE["orderedDiffIds"], [LAYER])
        self.assertIn("{{json .ID}}", FIELDS)
        self.assertNotIn("{{json .Id}}", FIELDS)
        self.assertNotIn("repoDigests", IMAGE)
        db = f"tillweave-inspection-db:sha-{SHA}"
        actual = inspect_fields(RAW, db, SHA, "v1.1.0")
        self.assertEqual(actual, {**IMAGE, "ref": db})
        # An upstream digest alone or stale project label cannot authorize the local derivative.
        for changed in ({"source": None, "revision": None, "version": None}, {"revision": "b"*40}, {"version": "v1.0.0"}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                inspect_fields({**RAW, "repoDigests": ["postgres@" + DIGEST], **changed}, db, SHA, "v1.1.0")

    def test_reject_wrong_identity(self):
        for key, value in (("revision", "d" * 40), ("source", "unrelated"), ("layers", []),
                           ("architecture", "arm64"), ("id", None)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                inspect_fields({**RAW, key: value}, REF, SHA, "v1.1.0")

    def test_scan_summary_does_not_export_raw_report(self):
        result = summarize_report(REPORT, "e" * 64, 0, REF, IMAGE)
        self.assertEqual(result["status"], "clear")
        self.assertEqual(result["packageCounts"]["os-pkgs"], 1)
        self.assertNotIn("private-free-form-target", str(result))
        self.assertNotIn("example", str(result))

    def test_known_findings_are_not_zero_or_raw_data(self):
        report = copy.deepcopy(REPORT)
        report["Results"].append({"Target": "fixture", "Class": "secret",
                                  "Secrets": [{"RuleID": "fixture-rule", "Match": "private fixture never export"}]})
        result = summarize_report(report, "e" * 64, 1, REF, IMAGE)
        self.assertEqual(result["status"], "findings")
        self.assertEqual(result["findingCounts"]["Secrets"], 1)
        self.assertNotIn("private fixture", str(result))
        with self.assertRaises(ValueError):
            summarize_report(report, "e" * 64, 0, REF, IMAGE)

    def test_malformed_scope_and_failed_execution_fail_closed(self):
        for change in ({"Results": []}, {"Results": None}, {"Metadata": {"ImageID": DIGEST, "DiffIDs": []}},
                       {"ArtifactName": "different"}, {"Trivy": {"Version": "0.0.0"}}):
            with self.subTest(change=list(change)), self.assertRaises(ValueError):
                summarize_report({**REPORT, **change}, "e" * 64, 0, REF, IMAGE)
        with self.assertRaises(ValueError):
            summarize_report(REPORT, "e" * 64, 1, REF, IMAGE)

    def test_tracked_source_requires_package_scope(self):
        report = {**REPORT, "ArtifactType": "filesystem", "ArtifactName": "/fixture"}
        with self.assertRaises(ValueError):
            summarize_report(report, "f" * 64, 0, "/fixture")
        report["Results"] = [{"Target": "fixture", "Class": "lang-pkgs", "Type": "npm", "Packages": [{"Name": "lib"}]}]
        with self.assertRaises(ValueError):
            summarize_report(report, "f" * 64, 0, "/fixture")
        report["Results"].append({"Target": "Dockerfile", "Class": "config", "Type": "dockerfile",
                                  "MisconfSummary": {"Successes": 1, "Failures": 0},
                                  "Misconfigurations": [{"ID": "fixture-check", "Status": "PASS"}]})
        clear = summarize_report(report, "f" * 64, 0, "/fixture")
        self.assertEqual(clear["status"], "clear")
        self.assertEqual(clear["configurationChecks"], {"passed": 1, "failed": 0})
        config = report["Results"][-1]
        config["Misconfigurations"][0]["Status"] = "FAIL"
        config["MisconfSummary"] = {"Successes": 0, "Failures": 1}
        failure = summarize_report(report, "f" * 64, 1, "/fixture")
        self.assertEqual(failure["findingCounts"]["Misconfigurations"], 1)
        with self.assertRaises(ValueError):
            summarize_report(report, "f" * 64, 0, "/fixture")
        config["MisconfSummary"]["Failures"] = 0
        with self.assertRaises(ValueError):
            summarize_report(report, "f" * 64, 1, "/fixture")
        config["MisconfSummary"] = {"Successes": 0, "Failures": 0}
        config["Misconfigurations"][0]["Status"] = "EXCEPTION"
        with self.assertRaises(ValueError):
            summarize_report(report, "f" * 64, 0, "/fixture")

    def test_unknown_class_type_or_disabled_fields_rejected(self):
        for change in ({"Class": "unknown"}, {"Type": "unlisted"},
                       {"Licenses": []}, {"CryptoAssets": []}, {"ExperimentalModifiedFindings": []},
                       {"Secrets": []}, {"Vulnerabilities": [{}]}, {"UnrecognizedPayload": []}):
            report = copy.deepcopy(REPORT)
            report["Results"][0].update(change)
            with self.subTest(change=list(change)), self.assertRaises(ValueError):
                summarize_report(report, "e" * 64, 0, REF, IMAGE)

    def test_diagnostic_has_only_allowlisted_metadata(self):
        report = copy.deepcopy(REPORT)
        report["Trivy"]["Version"] = "private fixture version"
        report["Results"].extend([{"Class": "private fixture class", "Target": "private fixture target"},
                                  {"Class": ["malformed private fixture"]}])
        diagnostic = scan_diagnostic("tracked-source", "RESULT_SCOPE", 1, report)
        self.assertEqual(diagnostic["resultClassCounts"],
                         {"os-pkgs": 1, "lang-pkgs": 0, "secret": 0, "config": 0, "unknown": 2})
        self.assertFalse(diagnostic["scannerVersionMatches"])
        self.assertTrue(diagnostic["schemaMatches"])
        self.assertEqual(diagnostic["exitCode"], 1)
        self.assertNotIn("private fixture", str(diagnostic))
        self.assertEqual(scan_diagnostic("private-stage", "private-error", "private-exit"),
                         {"stage": "unknown-stage", "code": "UNCLASSIFIED_REPORT", "exitCode": None})

    def test_missing_report_and_invalid_json_diagnostics_still_fail(self):
        path = Mock()
        path.is_file.return_value = False
        with patch("deploy.inspect_candidate.subprocess.run", return_value=Mock(returncode=2)), \
                patch("deploy.inspect_candidate.emit_scan_diagnostic") as diagnostic:
            with self.assertRaises(ValueError):
                scan("scanner", "fs", "/fixture", path, stage="tracked-source")
            diagnostic.assert_called_once_with("tracked-source", "MISSING_REPORT", 2, fatal="UNCLASSIFIED_FATAL")
        path.is_file.return_value = True
        path.read_bytes.return_value = b"invalid JSON private fixture"
        with patch("deploy.inspect_candidate.subprocess.run", return_value=Mock(returncode=1)), \
                patch("deploy.inspect_candidate.emit_scan_diagnostic") as diagnostic:
            with self.assertRaises(ValueError):
                scan("scanner", "fs", "/fixture", path, stage="tracked-source")
            diagnostic.assert_called_once_with("tracked-source", "REPORT_JSON", 1, fatal="UNCLASSIFIED_FATAL")

    def test_normal_scan_unchanged_and_no_error_diagnostic(self):
        path = Mock()
        path.is_file.return_value = True
        path.read_bytes.return_value = json.dumps(REPORT).encode()
        with patch("deploy.inspect_candidate.subprocess.run", return_value=Mock(returncode=0)), \
                patch("deploy.inspect_candidate.emit_scan_diagnostic") as diagnostic:
            result = scan("scanner", "image", REF, path, IMAGE, stage="api")
            self.assertEqual(result["status"], "clear")
            diagnostic.assert_not_called()

    def test_report_scope_failure_has_diagnostic_and_no_success(self):
        path = Mock()
        path.is_file.return_value = True
        report = copy.deepcopy(REPORT)
        report["Results"][0]["Class"] = "private fixture"
        path.read_bytes.return_value = json.dumps(report).encode()
        with patch("deploy.inspect_candidate.subprocess.run", return_value=Mock(returncode=0)), \
                patch("deploy.inspect_candidate.emit_scan_diagnostic") as diagnostic:
            with self.assertRaises(ValueError):
                scan("scanner", "image", REF, path, IMAGE, stage="api")
            diagnostic.assert_called_once_with("api", "RESULT_SCOPE", 0, report, REF, "UNCLASSIFIED_FATAL")

    def test_official_fatal_classification_is_static_and_redacted(self):
        prefix = b"2026-12-23T09:00:00Z\tFATAL\tFatal error\t"
        for message, expected in (
            (b"run error: init error: DB error: failed to download vulnerability DB: private", "VULNERABILITY_DATABASE"),
            (b"run error: init error: DB error: Java DB error: private", "JAVA_DATABASE"),
            (b"flag error: private", "FLAG_VALIDATION"),
            (b"remote Maven repositories returned 429 Too Many Requests for:", "MAVEN_RATE_LIMIT"),
            (b"remote Maven repository returned 429 Too Many Requests for private", "MAVEN_RATE_LIMIT"),
            (b"private 429 unknown", "UNCLASSIFIED_FATAL"),
            (b"run error: fs scan error: private", "FILESYSTEM_SCAN"),
            (b"run error: filesystem scan error: private", "UNCLASSIFIED_FATAL"),
            (b"run error: report error: private", "REPORT_WRITE"),
            (b"private unknown failure", "UNCLASSIFIED_FATAL"),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(fatal_category(prefix + message + b"\n"), expected)
        self.assertEqual(fatal_category(b"not a fatal record: run error: init error: DB error: private"), "UNCLASSIFIED_FATAL")
        self.assertEqual(fatal_category(b""), "UNCLASSIFIED_FATAL")
        result = scan_diagnostic("tracked-source", "MISSING_REPORT", 1, fatal="private")
        self.assertEqual(result["fatalCategory"], "UNCLASSIFIED_FATAL")
        self.assertNotIn("private", str(result))

    def test_database_preflight_uses_separate_official_commands_and_rejects_failure(self):
        with patch("deploy.inspect_candidate.run_scanner", return_value=(0, "UNCLASSIFIED_FATAL")) as runner:
            preflight_databases("scanner")
            self.assertEqual([entry.args[0] for entry in runner.call_args_list],
                             [["scanner", "fs", "--download-db-only", "--no-progress"],
                              ["scanner", "fs", "--download-java-db-only", "--no-progress"]])
        with patch("deploy.inspect_candidate.run_scanner",
                   side_effect=[(0, "UNCLASSIFIED_FATAL"), (1, "JAVA_DATABASE")]) as runner, \
                patch("deploy.inspect_candidate.emit_scan_diagnostic") as diagnostic:
            with self.assertRaises(ValueError):
                preflight_databases("scanner")
            self.assertEqual(runner.call_count, 2)
            diagnostic.assert_called_once_with("java-db", "DATABASE_PREFLIGHT", 1, fatal="JAVA_DATABASE")
        with patch("deploy.inspect_candidate.run_scanner",
                   return_value=(1, "UNCLASSIFIED_FATAL")) as runner, \
                patch("deploy.inspect_candidate.emit_scan_diagnostic"):
            with self.assertRaises(ValueError):
                preflight_databases("scanner")
            self.assertEqual(runner.call_count, 1)


    def test_source_preflight_uses_full_scanner_and_stops_on_failure(self):
        with patch("deploy.inspect_candidate.context") as identity, \
                patch("deploy.inspect_candidate.preflight_databases") as databases, \
                patch("deploy.inspect_candidate.scan_source") as source:
            calls = Mock()
            calls.attach_mock(identity, "identity")
            calls.attach_mock(databases, "databases")
            calls.attach_mock(source, "source")
            source.return_value = SOURCE_CLEAR
            self.assertEqual(source_preflight("scanner", "tracked"), 0)
            self.assertEqual([call[0] for call in calls.mock_calls], ["identity", "databases", "source"])
            source.return_value = SOURCE_NONCLEAR
            self.assertEqual(source_preflight("scanner", "tracked"), 1)
            source.side_effect = ValueError("invalid fixture")
            with self.assertRaises(ValueError):
                source_preflight("scanner", "tracked")
            source.reset_mock()
            databases.side_effect = ValueError("failed DB fixture")
            with self.assertRaises(ValueError):
                source_preflight("scanner", "tracked")
            source.assert_not_called()
            databases.reset_mock()
            identity.side_effect = ValueError("wrong source fixture")
            with self.assertRaises(ValueError):
                source_preflight("scanner", "tracked")
            databases.assert_not_called()

    def test_source_preflight_aggregate_is_only_fixed_counts_and_status(self):
        report = {**REPORT, "ArtifactType": "filesystem", "ArtifactName": "/private-fixture"}
        report["Results"] = [
            {"Target": "private-path", "Class": "lang-pkgs", "Type": "npm",
             "Packages": [{"Name": "private-package"}],
             "Vulnerabilities": [{"VulnerabilityID": "private-fixture-id"}]},
            {"Target": "private-path", "Class": "secret",
             "Secrets": [{"RuleID": "private-fixture-rule", "Match": "private-fixture-value"}]},
            {"Target": "private-path", "Class": "config", "Type": "dockerfile",
             "MisconfSummary": {"Successes": 0, "Failures": 1},
             "Misconfigurations": [{"ID": "private-fixture-check", "Status": "FAIL"}]},
        ]
        strict = summarize_report(report, "e" * 64, 1, "/private-fixture")
        expected = {"status": "findings",
                    "findingCounts": {"Vulnerabilities": 1, "Secrets": 1, "Misconfigurations": 1}}
        with patch("deploy.inspect_candidate.context"), patch("deploy.inspect_candidate.preflight_databases"), \
                patch("deploy.inspect_candidate.scan_source", return_value={**strict, "extra": "private-fixture"}), \
                patch("builtins.print") as output:
            self.assertEqual(source_preflight("scanner", "tracked"), 1)
            output.assert_called_once()
            text = output.call_args.args[0]
            self.assertTrue(text.startswith("Candidate source preflight aggregate: "))
            self.assertEqual(json.loads(text.split(": ", 1)[1]), expected)
            self.assertNotIn("private", text)
            self.assertNotIn("reportSha256", text)
        self.assertEqual(source_preflight_summary(SOURCE_CLEAR),
                         {"status": "clear", "findingCounts": SOURCE_CLEAR["findingCounts"]})

    def test_source_preflight_bad_summary_fails_without_aggregate(self):
        counts = SOURCE_CLEAR["findingCounts"]
        for bad in (
                None, {"status": "unknown"},
                {**SOURCE_CLEAR, "status": "private-fixture"},
                {**SOURCE_CLEAR, "exitCode": False},
                {**SOURCE_CLEAR, "exitCode": 1},
                {**SOURCE_CLEAR, "findingCounts": {**counts, "unknown": 0}},
                {**SOURCE_CLEAR, "findingCounts": {**counts, "Secrets": True}},
                {**SOURCE_CLEAR, "findingCounts": {**counts, "Secrets": -1}},
                {**SOURCE_CLEAR, "findingCounts": {**counts, "Secrets": 1_000_001}},
                {**SOURCE_NONCLEAR, "findingCounts": counts}):
            with self.subTest(bad=bad), patch("deploy.inspect_candidate.context"), \
                    patch("deploy.inspect_candidate.preflight_databases"), \
                    patch("deploy.inspect_candidate.scan_source", return_value=bad), \
                    patch("builtins.print") as output:
                with self.assertRaises(ValueError):
                    source_preflight("scanner", "tracked")
                output.assert_not_called()

    def test_source_scan_uses_fresh_private_report(self):
        with patch("deploy.inspect_candidate.tempfile.TemporaryDirectory") as directory, \
                patch("deploy.inspect_candidate.scan", return_value={"status": "clear"}) as scanner:
            directory.return_value.__enter__.return_value = "private-fixture"
            self.assertEqual(scan_source("scanner", "tracked"), {"status": "clear"})
            scanner.assert_called_once_with("scanner", "fs", str(Path("tracked").resolve()),
                                            Path("private-fixture") / "source.json", stage="tracked-source")
            directory.return_value.__exit__.assert_called_once()

    def test_final_scan_does_not_reuse_passing_preflight(self):
        clear = SOURCE_CLEAR
        findings = SOURCE_NONCLEAR
        output = mock_open()
        with patch("deploy.inspect_candidate.context", return_value=(SHA, "v1.1.0", "1", "1")), \
                patch("deploy.inspect_candidate.preflight_databases") as databases, \
                patch("deploy.inspect_candidate.scan_source", side_effect=[clear, findings]) as source, \
                patch("deploy.inspect_candidate.command") as command, \
                patch("deploy.inspect_candidate.inspect_image", return_value=IMAGE) as inspect, \
                patch("deploy.inspect_candidate.scan", return_value=clear) as images, \
                patch("deploy.inspect_candidate.tempfile.TemporaryDirectory") as directory, \
                patch("deploy.inspect_candidate.Path.open", output):
            directory.return_value.__enter__.return_value = "private-fixture"
            self.assertEqual(source_preflight("scanner", "tracked"), 0)
            output.assert_not_called()
            command.assert_not_called()
            self.assertEqual(main("scanner", "tracked", "inspection.json"), 1)
            self.assertEqual(source.call_count, 2)
            self.assertEqual(databases.call_count, 2)
            self.assertEqual([c.kwargs["stage"] for c in images.call_args_list], ["api", "web", "worker", "agent", "db"])
            self.assertEqual(inspect.call_count, 15)
            command.assert_not_called()  # all five candidates already built; no external substitute pull
            self.assertEqual(inspect.call_args_list[4].args, (f"tillweave-inspection-db:sha-{SHA}", SHA, "v1.1.0"))
            output.assert_called_once_with("x", encoding="utf-8")
            receipt = json.loads("".join(c.args[0] for c in output().write.call_args_list))
            self.assertEqual(receipt["scans"]["tracked-source"], findings)
            self.assertFalse(receipt["promotionAllowed"])

    def test_workflow_preflight_precedes_build_and_final_receipt(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/candidate-inspection.yml").read_text(encoding="utf-8")
        ordered = [
            'python3 deploy/check_version.py "$INTENDED_VERSION"',
            'git archive "$EXPECTED_SOURCE" | tar -x -C "$temp/tracked"',
            'sha256sum --check',
            'python3 deploy/inspect_candidate.py --source-preflight "$temp/trivy" "$temp/tracked"',
            'for component in api web worker agent; do',
            '-t "tillweave-inspection-db:sha-$EXPECTED_SOURCE" deploy/docker/postgres',
            'python3 deploy/inspect_candidate.py "$temp/trivy" "$temp/tracked" "$temp/inspection.json"',
            'path: ${{ runner.temp }}/tillweave-inspection-final/inspection.json',
        ]
        positions = [workflow.index(step) for step in ordered]
        self.assertEqual(positions, sorted(set(positions)))
        self.assertNotIn("continue-on-error:", workflow)
        pre = workflow[workflow.index('temp="$RUNNER_TEMP/tillweave-inspection"'):positions[4]]
        final = workflow[workflow.index('temp="$RUNNER_TEMP/tillweave-inspection-final"'):positions[-1]]
        archive = 'git archive "$EXPECTED_SOURCE" | tar -x -C "$temp/tracked"'
        digest = 'c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6'
        for phase in (pre, final):
            self.assertIn(archive, phase)
            self.assertIn(digest, phase)
            self.assertIn('mkdir "$temp" "$temp/tracked"', phase)
            self.assertLess(phase.index(archive), phase.index('sha256sum --check'))
            self.assertLess(phase.index('sha256sum --check'), phase.index('tar -xzf'))
        self.assertIn('archive="$RUNNER_TEMP/tillweave-inspection/trivy.tar.gz"', workflow)
        self.assertIn('tar -xzf "$archive" -C "$temp" trivy', final)
        self.assertEqual(workflow.count("git archive "), 2)
        self.assertEqual(workflow.count("curl --fail"), 1)
        self.assertLess(workflow.index("id: maven"), workflow.index('temp="$RUNNER_TEMP/tillweave-inspection"'))
        self.assertIn("fail-on-cache-miss: true", workflow)
        prepare = 'python3 deploy/prepare_maven_scan_cache.py "$temp/maven-home"'
        self.assertIn(prepare, pre)
        self.assertIn(prepare, final)
        self.assertIn('HOME="$temp/maven-home"', pre)
        self.assertIn('HOME="$temp/maven-home"', final)
        self.assertLess(final.index(prepare), final.index('cmp "$RUNNER_TEMP/tillweave-inspection/maven-poms.sha256"'))
        self.assertLess(final.index('cmp "$RUNNER_TEMP/tillweave-inspection/maven-poms.sha256"'), final.index('python3 deploy/inspect_candidate.py'))
        self.assertEqual(workflow.count("steps.maven.outputs.cache-matched-key"), 2)



if __name__ == "__main__":
    unittest.main()
