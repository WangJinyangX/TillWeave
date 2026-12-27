import copy
import subprocess
import unittest

from tests.check_candidate import read_manifest, review_config, review_containers, review_local_images, review_project_absence, SERVICES


class CandidateIdentityTest(unittest.TestCase):
    def setUp(self):
        self.images = {name: {"ref": f"candidate-{name}:fixture", "id": "sha256:" + digit * 64}
                       for name, digit in zip(sorted(set(SERVICES.values())), "12345")}
        self.config = {"services": {name: {"image": self.images[component]["ref"], "pull_policy": "never"}
                                    for name, component in SERVICES.items()}}
        self.source = copy.deepcopy(self.config)
        for name, service in self.source["services"].items():
            if name not in ("db", "migrate"):
                service.pop("image")
                service["build"] = {"context": name}
            service.pop("pull_policy")
        self.containers = {name: str(i) * 64 for i, name in enumerate(SERVICES, 1)}

    def inspect(self, *args):
        if args[:2] == ("image", "inspect"):
            return next(image["id"] for image in self.images.values() if image["ref"] == args[-1])
        return next(self.images[SERVICES[name]]["id"] for name, key in self.containers.items() if args[-1] == key)

    def test_candidate_manifest_requires_all_exact_identities(self):
        self.assertEqual(read_manifest({"images": self.images}), self.images)
        for wrong in ({"images": {}}, {"images": {**self.images, "worker": {"ref": "worker:latest", "id": "wrong"}}}):
            with self.assertRaises(ValueError):
                read_manifest(wrong)

    def test_full_and_base_config_only_use_exact_local_images(self):
        self.assertEqual(review_config(self.config, self.images, self.source), SERVICES)
        base = {"services": {k: v for k, v in self.config["services"].items() if k != "agent"}}
        self.assertNotIn("agent", review_config(base, self.images, {"services": {k: v for k, v in self.source["services"].items() if k != "agent"}}, include_agent=False))
        review_local_images(self.images, SERVICES, self.inspect)

    def test_build_pull_or_unexpected_reference_is_rejected(self):
        for change in ({"build": {}}, {"pull_policy": "always"}, {"pull_policy": None}, {"image": "other:tag"}):
            config = copy.deepcopy(self.config)
            config["services"]["worker"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                review_config(config, self.images, self.source)

    def test_non_image_overlays_are_rejected(self):
        for change in ({"volumes": [{"source": "/private", "target": "/data"}]},
                       {"ports": [{"published": "8080", "target": 8080}]},
                       {"environment": {"MODE": "unexpected"}}, {"command": ["unexpected"]}):
            config = copy.deepcopy(self.config)
            config["services"]["worker"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                review_config(config, self.images, self.source)
        for key in ("volumes", "networks", "secrets"):
            config = copy.deepcopy(self.config)
            config[key] = {"unexpected": {"name": "other-project"}}
            with self.subTest(key=key), self.assertRaises(ValueError):
                review_config(config, self.images, self.source)

    def test_project_preflight_rejects_existing_resources_and_failed_queries(self):
        project = "tillweave-app-test-001122abcdef"
        review_project_absence(project, lambda *_: "")
        review_project_absence("tillweave-test-001122abcdef", lambda *_: "")
        with self.assertRaises(ValueError):
            review_project_absence(project, lambda *args: project + "-api" if args[0] == "image" else "")
        for resource in ("ps", "volume", "network"):
            for labelled in (True, False):
                def collision(*args):
                    if args[0] == resource and (("--filter" in args) == labelled):
                        return "existing" if labelled else project + "_old"
                    return ""
                with self.subTest(resource=resource, labelled=labelled), self.assertRaises(ValueError):
                    review_project_absence(project, collision)
            def failed(*args):
                if args[0] == resource:
                    raise subprocess.CalledProcessError(1, args)
                return ""
            with self.subTest(resource=resource), self.assertRaises(subprocess.CalledProcessError):
                review_project_absence(project, failed)
        with self.assertRaises(ValueError):
            review_project_absence("tillweave", lambda *_: "")

    def test_local_missing_or_changed_image_is_rejected(self):
        with self.assertRaises(ValueError):
            review_local_images(self.images, SERVICES, lambda *_: "sha256:" + "f" * 64)

    def test_every_actual_container_including_migration_matches(self):
        entries = [f"{service}={container}" for service, container in self.containers.items()]
        review_containers(self.images, entries, self.inspect)
        with self.assertRaises(ValueError):
            review_containers(self.images, entries[:-1], self.inspect)
        def mismatch(*args):
            return "sha256:" + "f" * 64 if args[-1] == self.containers["migrate"] else self.inspect(*args)
        with self.assertRaises(ValueError):
            review_containers(self.images, entries, mismatch)

    def test_load_requires_exactly_two_distinct_workers_and_one_of_each_other_service(self):
        entries = [f"{service}={container}" for service, container in self.containers.items() if service != "agent"]
        second_worker = "a" * 64
        def inspect(*args):
            return self.images["worker"]["id"] if args[-1] == second_worker else self.inspect(*args)
        review_containers(self.images, entries + [f"worker={second_worker}"], inspect, mode="load-containers")
        for invalid in (entries, entries + [f"worker={self.containers['worker']}"],
                        entries + [f"worker={second_worker}", f"web={'b' * 64}"],
                        entries + [f"worker={second_worker}", f"agent={self.containers['agent']}"]):
            with self.assertRaises(ValueError):
                review_containers(self.images, invalid, inspect, mode="load-containers")
        def mismatching_worker(*args):
            return self.images["web"]["id"] if args[-1] == second_worker else self.inspect(*args)
        with self.assertRaises(ValueError):
            review_containers(self.images, entries + [f"worker={second_worker}"], mismatching_worker, mode="load-containers")

    def test_recovery_verifies_only_actual_db_but_requires_all_base_local_images(self):
        entry = f"db={self.containers['db']}"
        review_containers(self.images, [entry], self.inspect, mode="recovery-db")
        for invalid in ([], [entry, entry], [entry, f"migrate={self.containers['migrate']}"]):
            with self.assertRaises(ValueError):
                review_containers(self.images, invalid, self.inspect, mode="recovery-db")
        def mismatching_worker(*args):
            return self.images["web"]["id"] if args[-1] == self.images["worker"]["ref"] else self.inspect(*args)
        with self.assertRaises(ValueError):
            review_containers(self.images, [entry], mismatching_worker, mode="recovery-db")

    def test_only_random_test_project_forms_are_accepted(self):
        for project in ("tillweave-load-001122abcdef", "tillweave-recovery-001122abcdef",
                        "tillweave-recovery-001122abcdef-copy"):
            review_project_absence(project, lambda *_: "")
        for project in ("tillweave-dev", "tillweave-load-001122abcdef-copy", "tillweave-recovery-001122abcdef-copy-extra"):
            with self.assertRaises(ValueError):
                review_project_absence(project, lambda *_: "")


if __name__ == "__main__":
    unittest.main()
