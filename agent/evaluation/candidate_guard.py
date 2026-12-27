"""Shared strict database-isolation guard for synthetic model evaluations."""
import json
import math
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

DB_PATH = "/var/lib/postgresql"
PROJECT = re.compile(r"tillweave-app-test-[0-9a-f]{12}")


def ephemeral_database(mounts, legacy, configured, *, project=None, label=None):
    # Reject ordinary volumes/binds targeting the PostgreSQL data tree.
    if not isinstance(mounts, list) or not isinstance(legacy, dict) or not isinstance(configured, list):
        return False
    def related(path):
        return (isinstance(path, str) and
                (path == "/" or path == DB_PATH or path.startswith(DB_PATH + "/")
                 or DB_PATH.startswith(path.rstrip("/") + "/")))
    live = [m for m in mounts if related(m.get("Destination"))]
    declared = [m for m in configured if related(m.get("Target"))]
    if any(m.get("Type") != "tmpfs" or m.get("Destination") != DB_PATH for m in live):
        return False
    if any(m.get("Type") != "tmpfs" or m.get("Target") != DB_PATH for m in declared):
        return False
    if project is None:
        # Preserve the original docker run --tmpfs requirement.
        return DB_PATH in legacy
    return (isinstance(project, str) and PROJECT.fullmatch(project) is not None
            and label == project and len(live) <= 1 and len(declared) <= 1
            and (DB_PATH in legacy or len(declared) == 1)
            and (len(live) == 1 or DB_PATH in legacy))


def remaining(deadline):
    if not isinstance(deadline, (int, float)) or not math.isfinite(deadline):
        raise ValueError("Invalid synthetic model trial deadline")
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("Synthetic model trial deadline reached")
    return seconds


def candidate_deadline():
    if not os.environ.get("TW_CANDIDATE_TRIAL_PROJECT"):
        return None
    deadline = float(os.environ["TW_CANDIDATE_TRIAL_DEADLINE"])
    remaining(deadline)
    return deadline


def require_ephemeral_database(container, project=None, *, deadline=None, env=None):
    if project is not None and deadline is None:
        raise ValueError("Candidate database inspection requires a deadline")
    def inspect(template):
        options = {"timeout": remaining(deadline)} if deadline is not None else {}
        return json.loads(subprocess.check_output(
            ["docker", "inspect", "--format", template, container], text=True, env=env, **options))
    if not ephemeral_database(
            inspect("{{json .Mounts}}"),
            inspect("{{json .HostConfig.Tmpfs}}") or {},
            inspect("{{json .HostConfig.Mounts}}") or [],
            project=project,
            label=inspect('{{json (index .Config.Labels "com.docker.compose.project")}}') if project else None):
        raise SystemExit("Expected an explicitly isolated ephemeral test database")


@contextmanager
def transition_observer(container):
    # Starting Docker after the HTTP request can cost an entire model round.
    # Keep one psql session in autocommit so each poll sees new commits.
    candidate_deadline()
    command = ["docker", "exec", "-i", container, "psql", "-XAtq",
               "-U", "postgres", "-d", "tillweave", "-v", "ON_ERROR_STOP=1"]
    with ThreadPoolExecutor(max_workers=1) as reader, subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        def scalar(statement):
            deadline = candidate_deadline()
            print(statement + ";", file=process.stdin, flush=True)
            line = reader.submit(process.stdout.readline)
            try:
                # A database read cannot usefully outlive the 30-second investigation.
                timeout = 30 if deadline is None else min(30, remaining(deadline))
                value = line.result(timeout=timeout)
            except BaseException:
                process.kill()
                raise
            if not value:
                raise RuntimeError("Database observer closed before returning a result")
            return value.strip()

        if scalar("select 1") != "1":
            raise RuntimeError("Database observer did not become ready")
        yield scalar
