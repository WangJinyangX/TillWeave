"""Run the database-backed job consumer, without opening a network listener."""
import logging
import signal
import time

import psycopg

from worker import jobs, uploads
from worker.jobs import LeaseLost
from worker.publication import StaleInput


def run(conn, stopping):
    queues = (jobs, uploads)
    while not stopping():
        for queue in queues:
            if stopping():
                return
            lease = queue.claim(conn)
            if lease:
                break
        else:
            if not stopping():
                time.sleep(1)
            continue
        queues = (uploads, jobs) if queue is jobs else (jobs, uploads)
        try:
            queue.execute(conn, lease)
        except (StaleInput, LeaseLost) as error:
            logging.info("%s job=%s", type(error).__name__, lease.job)
        except (LookupError, PermissionError) as error:
            logging.warning("%s job=%s", type(error).__name__, lease.job)
        except psycopg.Error as error:
            logging.error("database error job=%s state=%s", lease.job, error.sqlstate)
            if conn.broken:
                raise SystemExit(1) from None


def main():
    stop_requested = False

    def stop(_signum, _frame):
        nonlocal stop_requested
        # Do not interrupt an acquired lease or its transaction from a signal handler.
        stop_requested = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with psycopg.connect(autocommit=True) as connection:
        run(connection, lambda: stop_requested)


if __name__ == "__main__":
    main()
