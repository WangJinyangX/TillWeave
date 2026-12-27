"""Fail-closed identity checks for the optional isolated candidate stack."""
import copy
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

COMPONENTS = {"api", "worker", "web", "agent", "db"}
SERVICES = {name: name for name in COMPONENTS} | {"migrate": "db"}
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
CONTAINER_ID = re.compile(r"[0-9a-f]{12,64}")
PROJECT = re.compile(r"tillweave-(?:(?:app-test|load|test)-[0-9a-f]{12}|recovery-[0-9a-f]{12}(?:-copy)?)")
IMAGE_FIELDS = {"image", "build", "pull_policy"}


def read_manifest(document):
    images = document.get("images") if isinstance(document, dict) else None
    if not isinstance(images, dict) or set(images) != COMPONENTS:
        raise ValueError("Expected five exact candidate component identities")
    for image in images.values():
        if (not isinstance(image, dict) or set(image) != {"ref", "id"}
                or not isinstance(image["ref"], str) or not image["ref"]
                or any(c.isspace() for c in image["ref"]) or image["ref"].startswith("-")
                or not isinstance(image["id"], str) or not DIGEST.fullmatch(image["id"])):
            raise ValueError("Invalid candidate component identity")
    return images


def expected_services(include_agent):
    return SERVICES if include_agent else {k: v for k, v in SERVICES.items() if k != "agent"}


def review_config(config, images, source_config, include_agent=True):
    services = config.get("services") if isinstance(config, dict) else None
    expected = expected_services(include_agent)
    if not isinstance(services, dict) or set(services) != set(expected):
        raise ValueError("Unexpected Compose candidate services")
    for service, component in expected.items():
        item = services[service]
        if (not isinstance(item, dict) or item.get("image") != images[component]["ref"]
                or item.get("build") is not None or item.get("pull_policy") != "never"):
            raise ValueError("Candidate Compose service must select the exact image without build or pull")
    def without_image_fields(document):
        result = copy.deepcopy(document)
        if set(result.get("services", {})) != set(expected):
            raise ValueError("Unexpected source Compose services")
        for item in result["services"].values():
            for field in IMAGE_FIELDS:
                item.pop(field, None)
        return result
    if without_image_fields(config) != without_image_fields(source_config):
        raise ValueError("Candidate overlay may not change mounts, networks, ports, environment or other service settings")
    return expected


def docker(*args):
    options = {}
    if os.environ.get("TW_CANDIDATE_TRIAL_PROJECT"):
        deadline = float(os.environ["TW_CANDIDATE_TRIAL_DEADLINE"])
        seconds = deadline - time.monotonic()
        if not math.isfinite(seconds) or seconds <= 0:
            raise TimeoutError("Synthetic model trial deadline reached")
        options["timeout"] = seconds
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True, **options).stdout.strip()


def isolated_project(project):
    if not PROJECT.fullmatch(project):
        raise ValueError("Expected a unique synthetic application test project name")


def review_project_absence(project, inspect=docker):
    isolated_project(project)
    label = f"label=com.docker.compose.project={project}"
    for command in (("ps", "-aq"), ("volume", "ls", "-q"), ("network", "ls", "-q")):
        if inspect(*command, "--filter", label):
            raise ValueError("Existing resources carry the synthetic project label")
    # Detect old/unlabelled names as well as Compose-labelled resources.
    for command, template in ((('ps', '-a'), '{{.Names}}'),
                              (('image', 'ls'), '{{.Repository}}'),
                              (('volume', 'ls'), '{{.Name}}'), (('network', 'ls'), '{{.Name}}')):
        names = inspect(*command, "--format", template).splitlines()
        if any(name == project or name.startswith((project + "-", project + "_")) for name in names):
            raise ValueError("Existing resource name collides with the synthetic project")


def render_configs(project, overlays, include_agent, inspect=docker, fixture=False):
    isolated_project(project)
    if len(overlays) != (2 if include_agent else 1):
        raise ValueError("Expected explicit candidate image overlay files")
    args = ["compose", "-p", project, "-f", "compose.yaml"]
    if include_agent:
        args += ["-f", "deploy/compose/agent.yaml"]
    if include_agent or fixture:
        args += ["-f", "tests/compose/app.yml"]
    baseline = json.loads(inspect(*args, "config", "--format", "json"))
    for overlay in overlays:
        args += ["-f", overlay]
    candidate = json.loads(inspect(*args, "config", "--format", "json"))
    return baseline, candidate


def review_local_images(images, expected, inspect=docker):
    for component in set(expected.values()):
        image = images[component]
        if inspect("image", "inspect", "--format", "{{.Id}}", image["ref"]) != image["id"]:
            raise ValueError("Local candidate image identity differs from manifest")


def review_containers(images, entries, inspect=docker, mode="containers"):
    # Named modes fix container multiplicities rather than letting callers relax checks.
    expected = SERVICES if mode == "containers" else expected_services(False)
    if mode == "recovery-db":
        counts = {"db": 1}
    elif mode in ("containers", "load-containers"):
        counts = {service: 2 if mode == "load-containers" and service == "worker" else 1
                  for service in expected}
    else:
        raise ValueError("Unknown container identity mode")
    containers = {service: [] for service in counts}
    seen = set()
    for entry in entries:
        service, sep, container = entry.partition("=")
        if not sep or service not in containers or not CONTAINER_ID.fullmatch(container) or container in seen:
            raise ValueError("Repeated or unexpected candidate container identity")
        containers[service].append(container)
        seen.add(container)
    if any(len(containers[service]) != count for service, count in counts.items()):
        raise ValueError("Candidate container multiplicity differs from required services")
    review_local_images(images, expected, inspect)
    for service, ids in containers.items():
        for container in ids:
            if inspect("inspect", "--format", "{{.Image}}", container) != images[expected[service]]["id"]:
                raise ValueError("Actual candidate container image differs from manifest")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "preflight":
        review_project_absence(sys.argv[2])
        print("Verified synthetic project has no existing resources")
        return
    if len(sys.argv) < 3:
        raise ValueError("Usage: check_candidate.py preflight project | manifest config|config-base|config-fixture project overlay... | manifest containers|load-containers|recovery-db service=id...")
    images = read_manifest(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    mode = sys.argv[2]
    if mode in ("config", "config-base", "config-fixture") and len(sys.argv) >= 5:
        include_agent = mode == "config"
        baseline, candidate = render_configs(sys.argv[3], sys.argv[4:], include_agent, fixture=mode == "config-fixture")
        expected = review_config(candidate, images, baseline, include_agent=include_agent)
        review_local_images(images, expected)
    elif mode in ("containers", "load-containers", "recovery-db"):
        review_containers(images, sys.argv[3:], mode=mode)
    else:
        raise ValueError("Unknown candidate identity validation mode")
    print(f"Verified candidate {mode} identity")


if __name__ == "__main__":
    main()
