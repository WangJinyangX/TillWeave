FROM python:3.13-alpine3.25@sha256:b47659d21a60135f52f162f9a9234784dcef99bdbaf6cd57c8486bfd0eddb29d
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --disable-pip-version-check --require-hashes -r requirements.txt \
    && python -m pip uninstall -y pip
COPY *.py worker/
USER 10001
ENV PYTHONDONTWRITEBYTECODE=1
# Check the existing consumer and a separate read-only database connection, not job execution.
HEALTHCHECK --interval=15s --timeout=5s --retries=4 CMD ["python", "-c", "from pathlib import Path; import psycopg; assert b'worker.run' in Path('/proc/1/cmdline').read_bytes().split(bytes([0])); connection = psycopg.connect(password=Path('/run/secrets/db_worker').read_text().rstrip(chr(10)), connect_timeout=3, autocommit=True); connection.execute('SELECT 1'); connection.close()"]
ENTRYPOINT ["sh", "-ec", "PGPASSWORD=$(cat /run/secrets/db_worker); export PGPASSWORD; exec python -m worker.run"]
