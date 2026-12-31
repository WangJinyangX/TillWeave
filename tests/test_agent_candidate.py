import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests import agent_candidate as candidate


class CandidateTrialTest(unittest.TestCase):
    def test_only_loopback(self):
        self.assertEqual(candidate.local_origin("127.0.0.1:49152"), "http://127.0.0.1:49152")
        for bad in ("127.0.0.1:0", "127.0.0.1:65536", "0.0.0.0:80", "https://127.0.0.1:80", "127.0.0.1:80/x"):
            with self.assertRaises(ValueError):
                candidate.local_origin(bad)

    def test_fixed_fixture_include(self):
        fixture = candidate.sql_fixture("demo.sql")
        self.assertNotIn("\\ir ../demo.sql", fixture)
        self.assertIn((candidate.ROOT/"db/demo.sql").read_text(encoding="utf-8"), fixture)

    def test_source_binding(self):
        head = "1" * 40
        self.assertEqual(candidate.source_commit({"source_commit": head}, head, True), head)
        for document, clean in (({}, True), ({"source_commit": "2" * 40}, True), ({"source_commit": head}, False)):
            with self.assertRaises(ValueError):
                candidate.source_commit(document, head, clean)

    def trial(self, mode):
        return candidate.Trial(mode, deadline=999999999, model_key=Path("synthetic-key"),
                               manifest=Path("synthetic-manifest"), overlays=[Path("base"), Path("agent")])

    def test_evaluation_has_only_synthetic_access(self):
        trial = self.trial("matrix")
        trial.env.update(TW_API_ORIGIN="http://127.0.0.1:49152", TW_TEST_DB="test-db",
                         PGPASSWORD="irrelevant", OPENAI_API_KEY="irrelevant", GIT_ASKPASS="irrelevant",
                         HTTP_PROXY="irrelevant", AWS_SECRET_ACCESS_KEY="irrelevant", PYTHONPATH="irrelevant")
        with patch.object(trial, "run") as run:
            trial.evaluation("acceptance.py", "partial")
        env = run.call_args.kwargs["env"]
        self.assertEqual(env["TW_API_ORIGIN"], trial.env["TW_API_ORIGIN"])
        for secret in ("TW_AGENT_TOKEN", "TW_DB_API", "TW_DB_WORKER", "TW_MODEL_KEY_FILE",
                       "PGPASSWORD", "OPENAI_API_KEY", "GIT_ASKPASS", "HTTP_PROXY",
                       "AWS_SECRET_ACCESS_KEY", "PYTHONPATH"):
            self.assertNotIn(secret, env)

    def test_exact_batch_scenario_uses_same_synthetic_db_and_no_provider_credentials_in_driver(self):
        trial=self.trial("scenarios")
        trial.env.update(TW_API_ORIGIN="http://127.0.0.1:49700",TW_TEST_DB="synthetic-id")
        with patch.object(trial,"compose") as compose:
            trial.publish("--store-coverage-fixture")
            payload=json.loads(compose.call_args.kwargs["data"])
            self.assertEqual(set(payload),{"generate.py","prepare.py","store_coverage_seed.py"})
            self.assertEqual(payload["store_coverage_seed.py"],(candidate.ROOT/"tests/fixtures/store_coverage_seed.py").read_text(encoding="utf8"))
        with patch.object(trial,"run") as run:
            trial.evaluation("store_coverage.py")
            env=run.call_args.kwargs["env"]
            self.assertEqual(env["TW_COVERAGE_DB"],"synthetic-id")
            self.assertEqual(env["TW_COVERAGE_PROVIDER_MODE"],"exact-candidate-live-service")
            self.assertNotIn("TW_MODEL_KEY_FILE",env)
            self.assertNotIn("TW_AGENT_TOKEN",env)
        with self.assertRaises(ValueError):
            self.trial("matrix").publish("--store-coverage-fixture")

    def test_failed_preflight_never_starts_or_cleans(self):
        trial = self.trial("matrix")
        with patch.object(trial, "check", side_effect=ValueError("collision")), patch.object(trial, "compose") as compose:
            with self.assertRaises(ValueError):
                trial.execute()
        compose.assert_not_called()

    def test_failed_start_owned_cleanup(self):
        trial = self.trial("matrix")
        with patch.object(trial, "check"), patch.object(trial, "compose", side_effect=[RuntimeError("start failed"), None]) as compose:
            with self.assertRaises(RuntimeError):
                trial.execute()
        self.assertEqual(compose.call_args_list[0].args[:4], ("up", "--no-build", "--pull", "never"))
        self.assertEqual(compose.call_args_list[-1].args, ("down",))

    def test_separate_projects_and_random_roles(self):
        first, second = self.trial("matrix"), self.trial("scenarios")
        self.assertNotEqual(first.project, second.project)
        self.assertNotEqual(first.env["TW_DB_API"], second.env["TW_DB_API"])
        self.assertEqual(len({first.env[k] for k in ("TW_DB_ADMIN", "TW_DB_MIGRATE", "TW_DB_API", "TW_DB_WORKER")}), 4)
    def test_only_allowlisted_host_environment(self):
        supplied = {"PATH": "bin", "SystemRoot": "system", "TEMP": "tmp", "USERPROFILE": "home",
                    "ProgramFiles": "windows-standard-apps", "ProgramData": "not-allowlisted",
                    "PGPASSWORD": "irrelevant", "OPENAI_API_KEY": "irrelevant", "GIT_ASKPASS": "irrelevant",
                    "HTTP_PROXY": "irrelevant", "DOCKER_HOST": "irrelevant", "PYTHONPATH": "irrelevant",
                    "TW_MODEL_KEY_FILE": "irrelevant"}
        self.assertEqual(candidate.host_environment(supplied),
                         {"PATH": "bin", "SystemRoot": "system", "TEMP": "tmp", "USERPROFILE": "home",
                          "ProgramFiles": "windows-standard-apps", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})

    def test_deadline_and_independent_cleanup(self):
        trial = self.trial("matrix")
        with patch.object(candidate, "remaining", side_effect=TimeoutError("expired")), patch.object(subprocess, "run") as run:
            with self.assertRaises(TimeoutError):
                trial.run(["fixture"])
            run.assert_not_called()
            trial.run(["cleanup"], cleanup=True)
            self.assertEqual(run.call_args.kwargs["timeout"], 90)

    def test_normal_command_remaining_bound(self):
        trial = self.trial("matrix")
        with patch.object(candidate, "remaining", return_value=1.25), patch.object(subprocess, "run") as run:
            trial.run(["fixture"])
            self.assertEqual(run.call_args.kwargs["timeout"], 1.25)
    def test_preflight_git_and_four_image_inspections_share_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            key, manifest, base, agent = (root / name for name in ("key", "manifest", "base", "agent"))
            for path in (key, base, agent):
                path.write_text("synthetic", encoding="utf-8")
            revision = "1" * 40
            manifest.write_text(json.dumps({"source_commit": revision, "images": {
                name: {"ref": "fixture:" + name, "id": "sha256:" + digit * 64}
                for name, digit in zip(("api","web","worker","agent","db"), "12345")
            }}), encoding="utf-8")
            env = {"TW_AGENT_ACCEPTANCE":"synthetic","TW_MODEL_KEY_FILE":str(key),
                   "TW_CANDIDATE_MANIFEST":str(manifest),"TW_IMAGE_FILE":str(base),
                   "TW_AGENT_IMAGE_FILE":str(agent),"PGPASSWORD":"irrelevant"}
            with patch.dict("os.environ", env, clear=True), patch.object(candidate.time,"monotonic",return_value=100), \
                    patch.object(candidate.subprocess,"check_output",side_effect=[revision,"",revision,revision,revision,revision]) as run, \
                    patch.object(candidate,"Trial") as trial, patch("builtins.print"):
                candidate.main()
            self.assertEqual(len(run.call_args_list), 6)
            self.assertTrue(all(call.kwargs["timeout"] == 3600 for call in run.call_args_list))
            self.assertTrue(all("PGPASSWORD" not in call.kwargs["env"] for call in run.call_args_list))
            self.assertEqual([c.kwargs["deadline"] for c in trial.call_args_list], [3700,3700])

    def test_nested_identity_docker_timeout_and_old_default(self):
        from tests import check_candidate
        with patch.dict("os.environ", {}, clear=True), patch.object(check_candidate.subprocess,"run") as run:
            run.return_value.stdout = "fixture"
            self.assertEqual(check_candidate.docker("version"), "fixture")
            self.assertNotIn("timeout", run.call_args.kwargs)
        with patch.dict("os.environ", {"TW_CANDIDATE_TRIAL_PROJECT":"fixture","TW_CANDIDATE_TRIAL_DEADLINE":"101"}, clear=True), \
                patch.object(check_candidate.time,"monotonic",return_value=100), patch.object(check_candidate.subprocess,"run") as run:
            run.return_value.stdout = "fixture"
            check_candidate.docker("version")
            self.assertEqual(run.call_args.kwargs["timeout"], 1)
        with patch.dict("os.environ", {"TW_CANDIDATE_TRIAL_PROJECT":"fixture","TW_CANDIDATE_TRIAL_DEADLINE":"100"}, clear=True), \
                patch.object(check_candidate.time,"monotonic",return_value=100), patch.object(check_candidate.subprocess,"run") as run:
            with self.assertRaises(TimeoutError):
                check_candidate.docker("version")
            run.assert_not_called()

    def test_candidate_http_hook_bounds_requests_without_network(self):
        from agent.evaluation import candidate_guard
        import httpx
        spec = importlib.util.spec_from_file_location("acceptance_fixture", candidate.ROOT/"agent/evaluation/acceptance.py")
        evaluation = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"candidate_guard": candidate_guard}):
            spec.loader.exec_module(evaluation)
        # A transport stub avoids host TLS setup entirely; no request is sent.
        original_client = httpx.Client
        def mocked_client(**kwargs):
            return original_client(transport=httpx.MockTransport(lambda request: httpx.Response(204)), **kwargs)
        with patch.object(httpx, "Client", side_effect=mocked_client):
            env = {"TW_API_ORIGIN":"http://127.0.0.1:49152"}
            with patch.dict("os.environ",env,clear=True):
                with evaluation.client() as client:
                    self.assertEqual(client.event_hooks["request"], [])
            env.update(TW_CANDIDATE_TRIAL_PROJECT="fixture", TW_CANDIDATE_TRIAL_DEADLINE="103")
            with patch.dict("os.environ",env,clear=True), patch.object(candidate_guard.time,"monotonic",return_value=100):
                with evaluation.client() as client:
                    request = httpx.Request("GET","http://127.0.0.1:49152/api/health")
                    self.assertEqual(len(client.event_hooks["request"]), 1)
                    client.event_hooks["request"][0](request)
                    self.assertEqual(request.extensions["timeout"], {"connect":3,"read":3,"write":3,"pool":3})
                    with patch.object(candidate_guard.time,"monotonic",return_value=103):
                        with self.assertRaises(TimeoutError):
                            client.event_hooks["request"][0](request)
    def transitions_fixture(self):
        from agent.evaluation import candidate_guard
        # These SQL-only contracts must not import the HTTP model client. The
        # actual transition integration is exercised by the synthetic acceptance.
        acceptance = SimpleNamespace(FIRST="fixture-first", SECOND="fixture-second",
                                     Session=None, verify=None, wait_for_api=None)
        spec = importlib.util.spec_from_file_location("transitions_fixture", candidate.ROOT/"agent/evaluation/transitions.py")
        transitions = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"acceptance": acceptance, "candidate_guard": candidate_guard}):
            spec.loader.exec_module(transitions)
        return transitions

    def test_transition_sql_old_default(self):
        transitions = self.transitions_fixture()
        with patch.dict("os.environ", {"TW_TEST_DB": "synthetic-id"}, clear=True), patch.object(subprocess,"run") as run:
            run.return_value.stdout = "fixture\n"
            self.assertEqual(transitions.sql("select 1"), "fixture")
            run.assert_called_once_with(["docker","exec","synthetic-id","psql","-XAtq","-U","postgres",
                                         "-d","tillweave","-v","ON_ERROR_STOP=1","-c","select 1"],
                                        check=True,capture_output=True,text=True)

    def test_transition_sql_candidate_deadline(self):
        transitions = self.transitions_fixture()
        env = {"TW_TEST_DB":"synthetic-id", "TW_CANDIDATE_TRIAL_PROJECT":"fixture", "TW_CANDIDATE_TRIAL_DEADLINE":"102.5"}
        with patch.dict("os.environ",env,clear=True), patch.object(transitions.time,"monotonic",return_value=100), \
                patch.object(subprocess,"run") as run:
            run.return_value.stdout = "fixture"
            self.assertEqual(transitions.sql("select 1"), "fixture")
            run.assert_called_once_with(["docker","exec","synthetic-id","psql","-XAtq","-U","postgres",
                                         "-d","tillweave","-v","ON_ERROR_STOP=1","-c","select 1"],
                                        check=True,capture_output=True,text=True,timeout=2.5)

    def test_transition_sql_expired_before_subprocess(self):
        transitions = self.transitions_fixture()
        env = {"TW_TEST_DB":"synthetic-id", "TW_CANDIDATE_TRIAL_PROJECT":"fixture", "TW_CANDIDATE_TRIAL_DEADLINE":"100"}
        with patch.dict("os.environ",env,clear=True), patch.object(transitions.time,"monotonic",return_value=100), \
                patch.object(subprocess,"run") as run:
            with self.assertRaises(TimeoutError):
                transitions.sql("select 1")
            run.assert_not_called()
