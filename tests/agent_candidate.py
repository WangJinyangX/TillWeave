"""Opt-in real-model acceptance using exact release candidates, not test image rebuilds."""
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.evaluation.candidate_guard import require_ephemeral_database, remaining
from tests.check_candidate import SERVICES, read_manifest

# Existing cases are fixed; each investigation has <=6 tools and <=7 model requests.
# No retry. The elapsed bound is separate from the provider's billed usage.
TOTAL_SECONDS = 3600
# Includes the bounded 5/6/10-store scenario plus one no-model incomplete snapshot.
# Each inquiry retains the existing six-tool budget and has no automatic retry.
LOOPBACK = re.compile(r"127\.0\.0\.1:([1-9][0-9]{0,4})")


# Only the OS/tool discovery paths needed by normal Windows/Linux CLI processes.
# Do not propagate arbitrary user configuration or credentials into evaluation.
OS_KEYS = ("PATH", "PATHEXT", "SystemRoot", "WINDIR", "SystemDrive", "COMSPEC",
           "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
           "APPDATA", "LOCALAPPDATA", "ProgramFiles")
EVALUATION_KEYS = ("TW_AGENT_ACCEPTANCE", "TW_BROWSER_PASS", "TW_API_ORIGIN",
                   "TW_TEST_DB", "TW_CANDIDATE_TRIAL_PROJECT", "TW_CANDIDATE_TRIAL_DEADLINE")


def host_environment(source=None):
    source = os.environ if source is None else source
    result = {key: source[key] for key in OS_KEYS if key in source}
    result.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    return result

def local_origin(address):
    match = LOOPBACK.fullmatch(address)
    if not match or int(match[1]) > 65535:
        raise ValueError("Expected an isolated loopback web port")
    return "http://" + address


def source_commit(document, current, clean):
    source = document.get("source_commit") if isinstance(document, dict) else None
    if not clean or not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{40}", source) or source != current:
        raise ValueError("Expected exact clean candidate source identity")
    return source

def sql_fixture(name):
    path = ROOT / "db/test" / name
    content = path.read_text(encoding="utf-8")
    if name == "demo.sql":
        include = "\\ir ../demo.sql"
        if content.count(include) != 1:
            raise ValueError("Unexpected synthetic demo include")
        content = content.replace(include, (ROOT / "db/demo.sql").read_text(encoding="utf-8"))
    return content


# Run only these allowlisted, tracked synthetic generators from a private temporary folder
# in the exact running Worker, without replacing any runtime module or image.
WORKER_FIXTURE = r"""
import json, os, pathlib, subprocess, sys, tempfile
payload = json.load(sys.stdin)
with tempfile.TemporaryDirectory(prefix="tw-fixture-") as root:
    demo = pathlib.Path(root) / "demo"
    demo.mkdir()
    for name in ("generate.py", "prepare.py"):
        (demo / name).write_text(payload[name], encoding="utf-8")
    env = os.environ | {"PYTHONPATH": root + ":/app",
                        "PGPASSWORD": pathlib.Path("/run/secrets/db_worker").read_text().strip()}
    if sys.argv[1:] == ["--store-coverage-fixture"]:
        if set(payload) != {"generate.py", "prepare.py", "store_coverage_seed.py"}:
            raise ValueError("Unexpected synthetic coverage inputs")
        (pathlib.Path(root)/"store_coverage_seed.py").write_text(payload["store_coverage_seed.py"],encoding="utf-8")
        env["TW_COVERAGE_FIXTURE"]="synthetic"
        command=["store_coverage_seed"]
    else:
        if set(payload) != {"generate.py","prepare.py"}:
            raise ValueError("Unexpected synthetic demo inputs")
        command=["demo.prepare",*sys.argv[1:]]
    subprocess.run([sys.executable,"-m",*command],cwd="/app",env=env,check=True)
"""


class Trial:
    def __init__(self, mode, *, deadline, model_key, manifest, overlays):
        self.mode, self.deadline = mode, deadline
        self.project = "tillweave-app-test-" + secrets.token_hex(6)
        self.env = host_environment()
        self.env.update({key: secrets.token_hex(32) for key in
                         ("TW_DB_ADMIN", "TW_DB_MIGRATE", "TW_DB_API", "TW_DB_WORKER", "TW_AGENT_TOKEN", "TW_BROWSER_PASS")})
        self.env.update(TW_MODEL_KEY_FILE=str(model_key), TW_WEB_PORT="0", TW_AGENT_ACCEPTANCE="synthetic",
                        COMPOSE_DISABLE_ENV_FILE="1", TW_CANDIDATE_TRIAL_PROJECT=self.project,
                        TW_CANDIDATE_TRIAL_DEADLINE=str(self.deadline))
        self.manifest, self.overlays = manifest, overlays
        self.prefix = ["docker", "compose", "-p", self.project,
                       "-f", "compose.yaml", "-f", "deploy/compose/agent.yaml", "-f", "tests/compose/app.yml"]
        for overlay in overlays:
            self.prefix += ["-f", str(overlay)]

    def run(self, args, *, data=None, capture=False, cleanup=False, env=None):
        limit = 90 if cleanup else remaining(self.deadline)
        result = subprocess.run(args, cwd=ROOT, env=self.env if env is None else env, input=data, encoding="utf-8",
                                stdout=subprocess.PIPE if capture else None,
                                check=True, timeout=limit)
        return result.stdout.strip() if capture else None

    def compose(self, *args, **kwargs):
        return self.run(self.prefix + list(args), **kwargs)

    def check(self, *args):
        self.run([sys.executable, "tests/check_candidate.py", *map(str,args)])

    def identities(self):
        ids = {service: self.compose("ps", "-aq", service, capture=True) for service in sorted(SERVICES)}
        self.check(self.manifest, "containers", *(f"{name}={id}" for name,id in ids.items()))
        return ids

    def psql(self, name, role="postgres"):
        # Docker exec inherits the explicitly generated synthetic password only.
        role_secret = {"postgres": "db_admin", "tw_api": "db_api", "tw_worker": "db_worker"}[role]
        self.compose("exec", "-T", "-e", "TW_BROWSER_PASS", "db", "sh", "-ec",
                     'PGPASSWORD=$(cat "/run/secrets/$2"); export PGPASSWORD; exec psql -X -U "$1" -d tillweave -v ON_ERROR_STOP=1 -f -',
                     "fixture", role, role_secret, data=sql_fixture(name))

    def publish(self, mode, *flags):
        payload = {name:(ROOT/"demo"/name).read_text(encoding="utf-8") for name in ("generate.py", "prepare.py")}
        if mode == "--store-coverage-fixture":
            if flags or self.mode != "scenarios":
                raise ValueError("Coverage fixture is only valid in an isolated scenario trial")
            payload["store_coverage_seed.py"]=(ROOT/"tests/fixtures/store_coverage_seed.py").read_text(encoding="utf-8")
        self.compose("exec", "-T", "worker", "python", "-c", WORKER_FIXTURE,
                     mode, *flags, data=json.dumps(payload))

    def evaluation(self, name, *args):
        env = host_environment(self.env)
        env.update({key: self.env[key] for key in EVALUATION_KEYS})
        if name=="store_coverage.py":
            if self.mode!="scenarios" or args:
                raise ValueError("Unexpected coverage evaluation")
            env.update(TW_COVERAGE_DB=env["TW_TEST_DB"],TW_COVERAGE_PROVIDER_MODE="exact-candidate-live-service")
        self.run([sys.executable, "agent/evaluation/" + name, *args], env=env)

    def execute(self):
        self.check(self.manifest, "config", self.project, *self.overlays)
        self.check("preflight", self.project)
        # Nothing can be stopped/removed until preflight has succeeded.
        try:
            self.compose("up", "--no-build", "--pull", "never", "-d", "--wait", "--wait-timeout", "180")
            ids = self.identities()
            require_ephemeral_database(ids["db"], self.project, deadline=self.deadline, env=host_environment(self.env))
            self.env["TW_API_ORIGIN"] = local_origin(self.compose("port", "web", "8080", capture=True))
            self.env["TW_TEST_DB"] = ids["db"]
            self.psql("isolation.sql", "tw_api")
            self.psql("isolation.sql", "tw_worker")
            self.psql("catalog.sql", "tw_api")
            self.psql("day_conflicts.sql")
            self.psql("demo.sql", "tw_api")
            self.publish("partial")
            self.psql("browser.sql")
            if self.mode == "matrix":
                self.evaluation("acceptance.py", "partial")
                self.publish("complete", "--inquiry")
                self.evaluation("acceptance.py", "complete")
                self.evaluation("transitions.py")
            else:
                self.publish("review", "--inquiry")
                self.evaluation("scenarios.py")
                # Prepare a fresh source in this same guarded candidate DB after the original scenarios.
                self.psql("store_contributions.sql")
                self.publish("--store-coverage-fixture")
                self.evaluation("store_coverage.py")
            if ids != self.identities():
                raise ValueError("Candidate container identities changed during trial")
        finally:
            self.compose("down", cleanup=True)


def main():
    deadline = time.monotonic() + TOTAL_SECONDS
    env = host_environment()
    if not __debug__ or os.environ.get("TW_AGENT_ACCEPTANCE") != "synthetic":
        raise SystemExit("Requires explicitly authorised synthetic model acceptance")
    key = Path(os.environ["TW_MODEL_KEY_FILE"]).resolve(strict=True)
    if not key.is_file() or key.is_relative_to(ROOT):
        raise SystemExit("Use an external, restricted model key file")
    manifest = Path(os.environ["TW_CANDIDATE_MANIFEST"]).resolve(strict=True)
    overlays = [Path(os.environ[name]).resolve(strict=True) for name in ("TW_IMAGE_FILE", "TW_AGENT_IMAGE_FILE")]
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True, env=env, timeout=remaining(deadline)).strip()
    document = json.loads(manifest.read_text(encoding="utf-8"))
    images = read_manifest(document)
    revision = source_commit(document, git("rev-parse", "HEAD"), not git("status", "--porcelain"))
    for component in ("api", "web", "worker", "agent"):
        actual = subprocess.check_output(
            ["docker", "image", "inspect", "--format",
             '{{index .Config.Labels "org.opencontainers.image.revision"}}', images[component]["id"]],
            cwd=ROOT, text=True, env=env, timeout=remaining(deadline)).strip()
        if actual != revision:
            raise ValueError("Candidate image revision differs from exact source")
    for mode in ("matrix", "scenarios"):
        Trial(mode, deadline=deadline, model_key=key, manifest=manifest, overlays=overlays).execute()
    print("Exact candidate synthetic real-model acceptance completed; reconcile actual provider usage separately")


if __name__ == "__main__":
    def terminate(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, terminate)
    main()
