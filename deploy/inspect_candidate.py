"""Collect allowlisted candidate facts, never raw reports or release authorization."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

COMPONENTS = ("api", "web", "worker", "agent", "db")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
SOURCE_URL = "https://github.com/WangJinyangX/TillWeave"
SCANNER_VERSION = "0.77.0"
FIELDS = (
    '{"id":{{json .ID}},"os":{{json .Os}},"architecture":{{json .Architecture}},'
    '"layers":{{json .RootFS.Layers}},"repoDigests":{{json .RepoDigests}},'
    '"source":{{json (index .Config.Labels "org.opencontainers.image.source")}},'
    '"revision":{{json (index .Config.Labels "org.opencontainers.image.revision")}},'
    '"version":{{json (index .Config.Labels "org.opencontainers.image.version")}}}'
)
# Trivy v0.77.0 pkg/types/report.go, pkg/fanal/types/const.go.
FINDINGS = ("Vulnerabilities", "Secrets", "Misconfigurations")
PACKAGE_TYPES = {
    "os-pkgs": set("activestate alma alpine amazon azurelinux bottlerocket cbl-mariner centos centos-stream "
                   "chainguard coreos debian echo fedora minimos opensuse opensuse-leap opensuse-tumbleweed "
                   "oracle photon redhat rocky slem sles ubuntu wolfi".split()),
    "lang-pkgs": set("bundler gemspec cargo composer composer-vendor npm bun nuget dotnet-core packages-props "
                     "pip pipenv poetry uv pylock conda-pkg conda-environment python-pkg node-pkg yarn pnpm "
                     "jar pom gradle sbt gobinary gomod javascript rustbinary conan cocoapods swift pub hex "
                     "bitnami julia kubernetes eks gke aks rke ocp".split()),
}
CONFIG_TYPES = set("json yaml dockerfile terraform terraformplan terraformplan-snapshot cloudformation "
                   "kubernetes helm cloud azure-arm ansible".split())


def postgres_ref(text):
    matches = re.findall(r"^x-postgres: &postgres (postgres@sha256:[0-9a-f]{64})$", text, re.M)
    if len(matches) != 1:
        raise ValueError("Expected one exact external database image")
    return matches[0]


def inspect_fields(raw, ref, source, version, external=False):
    if (raw.get("os") != "linux" or raw.get("architecture") != "amd64"
            or not isinstance(raw.get("id"), str) or not DIGEST.fullmatch(raw["id"])
            or not isinstance(raw.get("layers"), list) or not raw["layers"]
            or not all(isinstance(layer, str) and DIGEST.fullmatch(layer) for layer in raw["layers"])):
        raise ValueError("Missing candidate platform or image identity")
    identity = {"ref": ref, "id": raw["id"], "orderedDiffIds": raw["layers"]}
    if external:
        repos = raw.get("repoDigests")
        if not isinstance(repos, list) or not any(
                name + ref.removeprefix("postgres") in repos
                for name in ("postgres", "docker.io/library/postgres", "library/postgres")):
            raise ValueError("External database digest mismatch")
        identity["externalSource"] = "official-postgres"
    else:
        if (raw.get("source"), raw.get("revision"), raw.get("version")) != (SOURCE_URL, source, version):
            raise ValueError("Unexpected application image labels")
        identity["source"] = source
        identity["intendedVersion"] = version
    return identity


def summarize_report(report, report_sha, exit_code, expected_name, identity=None):
    artifact_type = "container_image" if identity else "filesystem"
    if (not isinstance(report, dict) or report.get("SchemaVersion") != 2
            or report.get("ArtifactName") != expected_name or report.get("ArtifactType") != artifact_type
            or not isinstance(report.get("Trivy"), dict)
            or report["Trivy"].get("Version") != SCANNER_VERSION
            or not re.fullmatch(r"[0-9a-f]{64}", report_sha)):
        raise ValueError("Unexpected scanner report identity")
    if identity:
        metadata = report.get("Metadata")
        if (not isinstance(metadata, dict) or metadata.get("ImageID") != identity["id"]
                or metadata.get("DiffIDs") != identity["orderedDiffIds"]):
            raise ValueError("Scanner image identity differs")
    results = report.get("Results")
    if not isinstance(results, list) or not results:
        raise ValueError("Missing scanner result scope")
    packages = {"os-pkgs": 0, "lang-pkgs": 0}
    counts = {key: 0 for key in FINDINGS}
    configuration_checks = {"passed": 0, "failed": 0}
    for result in results:
        if (not isinstance(result, dict) or not isinstance(result.get("Target"), str)
                or not result["Target"] or not isinstance(result.get("Class"), str)):
            raise ValueError("Malformed scanner result")
        classification = result["Class"]
        permitted = {"Target", "Class"}
        if classification in packages:
            permitted |= {"Type", "Packages", "Vulnerabilities"}
            if result.get("Type") not in PACKAGE_TYPES[classification]:
                raise ValueError("Unknown package scan type")
            entries = result.get("Packages", [])
            if (not isinstance(entries, list) or any(not isinstance(entry, dict)
                    or not isinstance(entry.get("Name"), str) or not entry["Name"] for entry in entries)):
                raise ValueError("Malformed package inventory")
            packages[classification] += len(entries)
            counts["Vulnerabilities"] += len(finding_rows(result, "Vulnerabilities", "VulnerabilityID"))
        elif classification == "secret":
            permitted |= {"Secrets"}
            counts["Secrets"] += len(finding_rows(result, "Secrets", "RuleID"))
        elif classification == "config" and identity is None:
            permitted |= {"Type", "MisconfSummary", "Misconfigurations"}
            if result.get("Type") not in CONFIG_TYPES:
                raise ValueError("Unknown configuration scan type")
            # --include-non-failures is enabled for the tracked-source scan.
            # The official summary counts PASS/FAIL; EXCEPTION is not accepted.
            rows = finding_rows(result, "Misconfigurations", "ID")
            status = [row.get("Status") for row in rows]
            if any(value not in ("PASS", "FAIL") for value in status):
                raise ValueError("Unknown or excepted configuration result")
            passed, failed = status.count("PASS"), status.count("FAIL")
            summary = result.get("MisconfSummary")
            if (not isinstance(summary, dict) or set(summary) != {"Successes", "Failures"}
                    or any(type(value) is not int or value < 0 for value in summary.values())
                    or summary != {"Successes": passed, "Failures": failed} or not rows):
                raise ValueError("Configuration summary and checks disagree")
            configuration_checks["passed"] += passed
            configuration_checks["failed"] += failed
            counts["Misconfigurations"] += failed
        else:
            raise ValueError("Unknown or disabled scanner result scope")
        # Official JSON omits unused fields. Reject unexpected fields rather
        # than interpreting ignored/modified/custom results as a clean scan.
        if set(result) - permitted:
            raise ValueError("Unexpected or disabled scanner result fields")
    if not packages["os-pkgs" if identity else "lang-pkgs"]:
        raise ValueError("Missing required package scan scope")
    if identity is None and not sum(configuration_checks.values()):
        raise ValueError("Missing tracked configuration scan scope")
    found = sum(counts.values())
    if exit_code != (1 if found else 0):
        raise ValueError("Scanner execution and findings disagree")
    return {"reportSha256": report_sha, "exitCode": exit_code,
            "resultCount": len(results), "packageCounts": packages,
            "configurationChecks": configuration_checks,
            "findingCounts": counts, "status": "findings" if found else "clear"}


def finding_rows(result, field, identifier):
    rows = result.get(field, [])
    if (not isinstance(rows, list) or any(not isinstance(row, dict)
            or not isinstance(row.get(identifier), str) or not row[identifier] for row in rows)):
        raise ValueError("Malformed scanner finding")
    return rows

def command(*args):
    return subprocess.run(args, check=True, capture_output=True).stdout


def inspect_image(ref, source, version, external=False):
    raw = json.loads(command("docker", "image", "inspect", "--format", FIELDS, ref))
    return inspect_fields(raw, ref, source, version, external)


# Error categories are intentionally static. Never render the scanner's raw
# diagnostic text, result targets, package names, or unrecognized strings.
REPORT_ERROR_CODES = {
    "Unexpected scanner report identity": "REPORT_IDENTITY",
    "Scanner image identity differs": "IMAGE_IDENTITY",
    "Missing scanner result scope": "MISSING_SCOPE",
    "Malformed scanner result": "MALFORMED_RESULT",
    "Unknown package scan type": "PACKAGE_TYPE",
    "Malformed package inventory": "MALFORMED_PACKAGES",
    "Unknown configuration scan type": "CONFIG_TYPE",
    "Unknown or excepted configuration result": "CONFIG_STATUS",
    "Configuration summary and checks disagree": "CONFIG_COUNTS",
    "Unknown or disabled scanner result scope": "RESULT_SCOPE",
    "Unexpected or disabled scanner result fields": "RESULT_FIELDS",
    "Missing required package scan scope": "PACKAGE_SCOPE",
    "Missing tracked configuration scan scope": "CONFIG_SCOPE",
    "Scanner execution and findings disagree": "EXIT_COUNTS",
    "Malformed scanner finding": "MALFORMED_FINDING",
}
DIAGNOSTIC_CODES = set(REPORT_ERROR_CODES.values()) | {
    "SCANNER_EXECUTION", "MISSING_REPORT", "REPORT_READ", "REPORT_JSON", "UNCLASSIFIED_REPORT", "DATABASE_PREFLIGHT"
}


# v0.77.0 pkg/log/handler.go writes a timestamp, FATAL level, message, and
# nested error separated by tabs. Only classify its fixed error wrappers.
FATAL_PREFIXES = (
    ("run error: init error: DB error: Java DB error:", "JAVA_DATABASE"),
    ("run error: init error: DB error:", "VULNERABILITY_DATABASE"),
    ("flag bind error:", "FLAG_VALIDATION"),
    ("flag error:", "FLAG_VALIDATION"),
    ("unknown flag:", "FLAG_VALIDATION"),
    ("remote Maven repositories returned 429 Too Many Requests for:", "MAVEN_RATE_LIMIT"),
    ("remote Maven repository returned 429 Too Many Requests for ", "MAVEN_RATE_LIMIT"),
    ("run error: fs scan error:", "FILESYSTEM_SCAN"),
    ("run error: image scan error:", "IMAGE_SCAN"),
    ("run error: filter error:", "FILTER"),
    ("run error: report error:", "REPORT_WRITE"),
    ("pre run error:", "PRE_RUN"),
    ("post run error:", "POST_RUN"),
    ("run error: init error:", "INITIALIZATION"),
)
FATAL_CODES = {code for _, code in FATAL_PREFIXES} | {"UNCLASSIFIED_FATAL"}
DB_PREFLIGHTS = (("vulnerability-db", "--download-db-only"),
                 ("java-db", "--download-java-db-only"))


def fatal_category(data):
    # Tail only; strip ANSI color escapes, never log the untrusted message.
    data = re.sub(rb"\x1b\[[0-9;]*m", b"", data)
    for line in reversed(data.splitlines()):
        match = re.fullmatch(rb"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})\tFATAL\t(?:Fatal error|Error)\t(.*)", line)
        if match:
            message = match.group(1)
            for prefix, code in FATAL_PREFIXES:
                if message.startswith(prefix.encode("ascii")):
                    return code
            return "UNCLASSIFIED_FATAL"
    return "UNCLASSIFIED_FATAL"


def run_scanner(arguments):
    # This file is private to the runner and automatically discarded. Only a
    # bounded tail is classified; stdout and raw stderr are never published.
    with tempfile.TemporaryFile() as stderr:
        process = subprocess.run(arguments, stdout=subprocess.DEVNULL, stderr=stderr)
        size = stderr.seek(0, os.SEEK_END)
        stderr.seek(max(0, size - 65536))
        category = fatal_category(stderr.read(65536))
    return process.returncode, category


def preflight_databases(scanner):
    # Official DB-only commands are separate and use the same default cache
    # and repository configuration as the subsequent unmodified scans.
    for stage, flag in DB_PREFLIGHTS:
        print("Candidate database preflight: " + stage, flush=True)
        try:
            exit_code, category = run_scanner([scanner, "fs", flag, "--no-progress"])
        except OSError:
            emit_scan_diagnostic(stage, "SCANNER_EXECUTION", None)
            raise
        if exit_code != 0:
            emit_scan_diagnostic(stage, "DATABASE_PREFLIGHT", exit_code, fatal=category)
            raise ValueError("Scanner database preflight failed")


def scan_diagnostic(stage, code, exit_code, report=None, expected_target=None, fatal=None):
    result = {"stage": stage if stage in (*COMPONENTS, "tracked-source", "vulnerability-db", "java-db") else "unknown-stage",
              "code": code if code in DIAGNOSTIC_CODES else "UNCLASSIFIED_REPORT",
              "exitCode": exit_code if type(exit_code) is int else None}
    if fatal is not None:
        result["fatalCategory"] = fatal if fatal in FATAL_CODES else "UNCLASSIFIED_FATAL"
    if isinstance(report, dict):
        trivy = report.get("Trivy")
        classes = {name: 0 for name in (*PACKAGE_TYPES, "secret", "config", "unknown")}
        items = report.get("Results")
        if isinstance(items, list):
            for item in items:
                classification = item.get("Class") if isinstance(item, dict) else None
                key = classification if isinstance(classification, str) and classification in classes else "unknown"
                classes[key] += 1
        result.update({
            "schemaMatches": type(report.get("SchemaVersion")) is int and report["SchemaVersion"] == 2,
            "scannerVersionMatches": isinstance(trivy, dict) and trivy.get("Version") == SCANNER_VERSION,
            "artifactTypeMatches": report.get("ArtifactType") == ("filesystem" if stage == "tracked-source" else "container_image"),
            "artifactNameMatches": isinstance(expected_target, str) and report.get("ArtifactName") == expected_target,
            "resultsAreList": isinstance(items, list),
            "resultClassCounts": classes,
        })
    return result


def emit_scan_diagnostic(stage, code, exit_code, report=None, expected_target=None, fatal=None):
    print("Candidate inspection diagnostic: " +
          json.dumps(scan_diagnostic(stage, code, exit_code, report, expected_target, fatal), sort_keys=True), flush=True)


def scan(scanner, target_type, target, raw_path, identity=None, *, stage):
    scanners = "vuln,secret" if identity else "vuln,secret,misconfig"
    flags = ["--image-src", "docker"] if identity else ["--include-non-failures"]
    try:
        exit_code, category = run_scanner(
            [scanner, target_type, *flags, "--no-progress", "--scanners", scanners,
             "--severity", "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL", "--ignorefile", os.devnull,
             "--list-all-pkgs", "--exit-code", "1", "--format", "json", "-o", str(raw_path), target]
        )
    except OSError:
        emit_scan_diagnostic(stage, "SCANNER_EXECUTION", None)
        raise
    if not raw_path.is_file():
        emit_scan_diagnostic(stage, "MISSING_REPORT", exit_code, fatal=category)
        raise ValueError("Scanner did not produce a report")
    try:
        raw = raw_path.read_bytes()
    except OSError:
        emit_scan_diagnostic(stage, "REPORT_READ", exit_code, fatal=category)
        raise
    try:
        report = json.loads(raw)
    except (ValueError, UnicodeError):
        emit_scan_diagnostic(stage, "REPORT_JSON", exit_code, fatal=category)
        raise
    try:
        return summarize_report(report, hashlib.sha256(raw).hexdigest(),
                                exit_code, target, identity)
    except (ValueError, KeyError, TypeError) as error:
        code = REPORT_ERROR_CODES.get(str(error), "UNCLASSIFIED_REPORT")
        emit_scan_diagnostic(stage, code, exit_code, report, target, category)
        raise


def context():
    source = os.environ["EXPECTED_SOURCE"]
    version = os.environ["INTENDED_VERSION"]
    run = os.environ["GITHUB_RUN_ID"]
    attempt = os.environ["GITHUB_RUN_ATTEMPT"]
    if (not re.fullmatch(r"[0-9a-f]{40}", source) or source != os.environ["GITHUB_SHA"]
            or source != command("git", "rev-parse", "HEAD").decode().strip()
            or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", version)
            or not all(re.fullmatch(r"[1-9][0-9]*", value) for value in (run, attempt))):
        raise ValueError("Unexpected source or workflow identity")
    return source, version, run, attempt


def scan_source(scanner, tracked):
    with tempfile.TemporaryDirectory(prefix="tillweave-source-scan-") as private:
        print("Inspecting tracked source", flush=True)
        return scan(scanner, "fs", str(Path(tracked).resolve()),
                    Path(private) / "source.json", stage="tracked-source")


def source_preflight_summary(summary):
    # Consume only the already strict source scan result. Even if its shape
    # changes, never emit unbounded or arbitrary scanner output.
    if not isinstance(summary, dict):
        raise ValueError("Invalid source preflight summary")
    counts = summary.get("findingCounts")
    if (not isinstance(counts, dict) or set(counts) != set(FINDINGS)
            or any(type(count) is not int or not 0 <= count <= 1_000_000
                   for count in counts.values())):
        raise ValueError("Invalid source preflight counts")
    expected = "findings" if any(counts.values()) else "clear"
    if (summary.get("status") != expected or type(summary.get("exitCode")) is not int
            or summary["exitCode"] != int(expected != "clear")):
        raise ValueError("Inconsistent source preflight summary")
    return {"status": expected, "findingCounts": {key: counts[key] for key in FINDINGS}}


def source_preflight(scanner, tracked):
    context()
    preflight_databases(scanner)
    # A fresh, full scan is required again after the builds. The preliminary
    # aggregate is diagnostic only, not a final report or release evidence.
    summary = source_preflight_summary(scan_source(scanner, tracked))
    print("Candidate source preflight aggregate: " + json.dumps(summary, sort_keys=True), flush=True)
    return int(summary["status"] != "clear")


def main(scanner, tracked, output):
    source, version, run, attempt = context()
    tracked = str(Path(tracked).resolve())
    database = postgres_ref((Path(tracked) / "deploy/compose/database.yaml").read_text(encoding="utf-8"))
    refs = {component: f"tillweave-inspection-{component}:sha-{source}"
            for component in COMPONENTS if component != "db"}
    refs["db"] = database
    command("docker", "pull", "--platform", "linux/amd64", database)
    images = {name: inspect_image(ref, source, version, name == "db") for name, ref in refs.items()}
    preflight_databases(scanner)
    scans = {"tracked-source": scan_source(scanner, tracked)}
    with tempfile.TemporaryDirectory(prefix="tillweave-candidate-") as private:
        raw_dir = Path(private)
        for name, ref in refs.items():
            print(f"Inspecting {name}", flush=True)
            scans[name] = scan(scanner, "image", ref, raw_dir / f"{name}.json", images[name], stage=name)
            if inspect_image(ref, source, version, name == "db") != images[name]:
                raise ValueError("Candidate image changed during scan")
    if images != {name: inspect_image(ref, source, version, name == "db") for name, ref in refs.items()}:
        raise ValueError("Candidate image identity changed")
    receipt = {"schemaVersion": 1, "source": source, "intendedVersion": version,
               "runId": run, "runAttempt": attempt, "platform": "linux/amd64",
               "scannerVersion": SCANNER_VERSION, "images": images, "scans": scans,
               "promotionAllowed": False, "sourceDistributionVerified": False,
               "isolatedBusinessAcceptanceVerified": False}
    with Path(output).open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")
    return int(any(summary["status"] != "clear" for summary in scans.values()))


if __name__ == "__main__":
    try:
        if len(sys.argv) == 4 and sys.argv[1] == "--source-preflight":
            sys.exit(source_preflight(*sys.argv[2:]))
        sys.exit(main(*sys.argv[1:]))
    except (ValueError, KeyError, OSError, TypeError, subprocess.CalledProcessError):
        # No raw scanner data, subprocess output or configuration in CI logs.
        sys.exit("Candidate inspection incomplete; no successful receipt.")
