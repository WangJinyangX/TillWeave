"""Shared strict database-isolation guard for synthetic model evaluations."""
import json
import math
import os
import re
import subprocess
import time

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
