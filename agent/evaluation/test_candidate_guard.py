import unittest
from unittest.mock import patch
from agent.evaluation.candidate_guard import DB_PATH, ephemeral_database, remaining, candidate_deadline, require_ephemeral_database


class CandidateGuardTest(unittest.TestCase):
    project = "tillweave-app-test-aabbccddeeff"
    live = [{"Type": "tmpfs", "Destination": DB_PATH}]
    declared = [{"Type": "tmpfs", "Target": DB_PATH}]

    def check(self, mounts, legacy, configured, label=None):
        return ephemeral_database(mounts, legacy, configured, project=self.project, label=label or self.project)

    def test_old_run(self):
        self.assertTrue(ephemeral_database([], {DB_PATH: ""}, []))
        self.assertFalse(ephemeral_database([], {}, self.declared))

    def test_compose_tmpfs(self):
        self.assertTrue(self.check(self.live, {}, self.declared))
        self.assertTrue(self.check([], {DB_PATH: ""}, []))
        self.assertTrue(self.check([], {DB_PATH: "uid=70,gid=70,mode=0700"}, []))
        self.assertFalse(self.check([{"Type": "volume", "Destination": DB_PATH}],
                                    {DB_PATH: "uid=70,gid=70,mode=0700"}, []))

    def test_no_mount_or_label(self):
        self.assertFalse(self.check([], {}, []))
        self.assertFalse(self.check(self.live, {}, self.declared, "tillweave-dev"))
        self.assertFalse(self.check([], {}, self.declared))

    def test_volume_or_bind_rejected(self):
        for kind in ("volume", "bind"):
            for path in (DB_PATH, DB_PATH + "/data", "/var/lib", "/"):
                self.assertFalse(self.check(self.live + [{"Type": kind, "Destination": path}], {}, self.declared))
                self.assertFalse(self.check(self.live, {}, self.declared + [{"Type": kind, "Target": path}]))
    def test_deadline_validation(self):
        with patch("agent.evaluation.candidate_guard.time.monotonic", return_value=100):
            self.assertEqual(remaining(102.5), 2.5)
            for deadline in (100, 99):
                with self.assertRaises(TimeoutError):
                    remaining(deadline)
            for deadline in (float("nan"), float("inf"), "102"):
                with self.assertRaises(ValueError):
                    remaining(deadline)
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(candidate_deadline())

    def test_candidate_guard_requires_bounded_inspection(self):
        with patch("agent.evaluation.candidate_guard.subprocess.check_output") as run:
            with self.assertRaises(ValueError):
                require_ephemeral_database("mock-id", self.project)
            run.assert_not_called()
            with patch("agent.evaluation.candidate_guard.remaining", side_effect=TimeoutError("expired")):
                with self.assertRaises(TimeoutError):
                    require_ephemeral_database("mock-id", self.project, deadline=100)
            run.assert_not_called()

    def test_candidate_guard_passes_remaining_to_every_inspection(self):
        with patch("agent.evaluation.candidate_guard.subprocess.check_output", side_effect=[
                '[{"Type":"tmpfs","Destination":"/var/lib/postgresql"}]', '{}',
                '[{"Type":"tmpfs","Target":"/var/lib/postgresql"}]', '"' + self.project + '"']) as run:
            with patch("agent.evaluation.candidate_guard.remaining", side_effect=[4, 3, 2, 1]):
                require_ephemeral_database("mock-id", self.project, deadline=100, env={"PATH":"fixture"})
            self.assertEqual([call.kwargs["timeout"] for call in run.call_args_list], [4,3,2,1])
            self.assertTrue(all(call.kwargs["env"] == {"PATH":"fixture"} for call in run.call_args_list))
