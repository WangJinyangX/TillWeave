"""Verify the consumer's shutdown boundary with synthetic queue and connection fixtures."""
import os
import select
import signal
import subprocess
import sys
import textwrap
import unittest
from unittest.mock import patch

from worker import run as consumer


SETUP = textwrap.dedent("""
    import os
    import signal
    from contextlib import contextmanager
    from worker import run as consumer

    @contextmanager
    def connect(**kwargs):
        assert kwargs == {"autocommit": True}
        yield object()
        print("closed", flush=True)

    def unexpected(*_):
        raise AssertionError("claimed another job after shutdown")

    consumer.psycopg.connect = connect
    consumer.jobs.claim = unexpected
    consumer.uploads.claim = unexpected
    consumer.jobs.execute = unexpected
    consumer.uploads.execute = unexpected
""")


def completed(script):
    result = subprocess.run([sys.executable, "-u", "-c", SETUP + textwrap.dedent(script)],
                            capture_output=True, text=True, timeout=10, check=True)
    return result.stdout.splitlines()


@unittest.skipUnless(os.name == "posix", "worker signal handling is a Linux container contract")
class SignalShutdown(unittest.TestCase):
    def test_idle_process_accepts_external_sigterm(self):
        script = SETUP + textwrap.dedent("""
            announced = False

            def idle(_):
                global announced
                if not announced:
                    print("ready", flush=True)
                    announced = True
                return None

            consumer.jobs.claim = idle
            consumer.uploads.claim = lambda _: None
            consumer.main()
        """)
        process = subprocess.Popen([sys.executable, "-u", "-c", script], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        try:
            self.assertTrue(select.select([process.stdout], [], [], 10)[0], "worker never became ready")
            self.assertEqual(process.stdout.readline().strip(), "ready")
            process.send_signal(signal.SIGTERM)
            output, error = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, error)
            self.assertEqual(output.splitlines(), ["closed"])
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)

    def test_signal_between_empty_claims_prevents_next_claim(self):
        self.assertEqual(completed("""
            def claim(_):
                os.kill(os.getpid(), signal.SIGTERM)
                print("empty claim", flush=True)
                return None

            consumer.jobs.claim = claim
            consumer.main()
        """), ["empty claim", "closed"])

    def test_signal_during_claim_still_processes_acquired_lease(self):
        self.assertEqual(completed("""
            lease = object()

            def claim(_):
                os.kill(os.getpid(), signal.SIGTERM)
                print("acquired", flush=True)
                return lease

            def execute(_, actual):
                assert actual is lease
                print("completed", flush=True)

            consumer.jobs.claim = claim
            consumer.jobs.execute = execute
            consumer.main()
        """), ["acquired", "completed", "closed"])

    def test_signal_during_execution_does_not_interrupt_acquired_lease(self):
        self.assertEqual(completed("""
            lease = object()

            def execute(_, actual):
                assert actual is lease
                print("started", flush=True)
                os.kill(os.getpid(), signal.SIGINT)
                print("completed", flush=True)

            consumer.jobs.claim = lambda _: lease
            consumer.jobs.execute = execute
            consumer.main()
        """), ["started", "completed", "closed"])


class ConsumerLoop(unittest.TestCase):
    def test_normal_rotation_between_queues(self):
        stopped = False
        conn = object()
        recompute, upload = object(), object()
        executed = []

        def complete_recompute(actual, lease):
            self.assertIs(actual, conn)
            executed.append(lease)

        def complete_upload(actual, lease):
            nonlocal stopped
            self.assertIs(actual, conn)
            executed.append(lease)
            stopped = True

        with patch.object(consumer.jobs, "claim", return_value=recompute) as claim_job, \
                patch.object(consumer.uploads, "claim", return_value=upload) as claim_upload, \
                patch.object(consumer.jobs, "execute", side_effect=complete_recompute), \
                patch.object(consumer.uploads, "execute", side_effect=complete_upload):
            consumer.run(conn, lambda: stopped)
        self.assertEqual(executed, [recompute, upload])
        claim_job.assert_called_once_with(conn)
        claim_upload.assert_called_once_with(conn)
